"""Distributed and atomic request rate limiting.

Scope:
- Multi-replica production: Uses Redis (`REDIS_URL`) with an atomic Lua script over
  unique sorted-set members, preventing race conditions across horizontally scaled API replicas.
  In production mode (`APP_ENV=production`), missing Redis or connection failure fails closed.
- Development / Single-replica test: Uses thread-safe sliding window counter when
  explicitly configured or running outside production.

Authentication and sensitive endpoints get a much tighter budget than ordinary traffic
to prevent credential guessing, stuffing, and token enumeration.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict
from threading import Lock
from typing import Any, Protocol
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings

logger = logging.getLogger(__name__)

# Paths where a wrong guess or repeated abuse is critical.
SENSITIVE_SUFFIXES = (
    "/security/auth/login",
    "/security/bootstrap",
    "/security/auth/mfa/confirm",
    "/security/auth/mfa/enrol",
    "/portal/login",
    "/portal/activate",
    "/portal/auth/login",
    "/portal/auth/activate",
    "/portal/messages",
)

# Atomic Lua script for sliding window rate limiter in Redis.
# KEYS[1]: rate limit key (e.g. rate_limit:auth:1.2.3.4)
# ARGV[1]: current timestamp (float seconds)
# ARGV[2]: window duration (float seconds)
# ARGV[3]: max limit (integer)
# ARGV[4]: unique member identifier (e.g. <timestamp>:<uuid>)
# Returns: {allowed (1 or 0), retry_after (seconds), current_count (integer)}
LUA_RATE_LIMIT_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

local cutoff = now - window
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local current_count = redis.call('ZCARD', key)

if current_count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = window
    if oldest and #oldest >= 2 then
        local oldest_time = tonumber(oldest[2])
        if oldest_time then
            retry_after = math.max(1, math.ceil(window - (now - oldest_time)))
        end
    end
    return {0, retry_after, current_count}
else
    redis.call('ZADD', key, now, member)
    redis.call('EXPIRE', key, math.ceil(window + 1))
    return {1, 0, current_count + 1}
end
"""


def validate_redis_url(url: str | None, *, is_production: bool = False) -> tuple[bool, str]:
    """Validate Redis URL format and reject malformed/unexpanded variables or missing auth in production."""
    if not url:
        return False, "REDIS_URL is missing"
    if not (url.startswith("redis://") or url.startswith("rediss://")):
        return False, "REDIS_URL must start with redis:// or rediss://"
    if "${" in url or "}" in url:
        return False, "REDIS_URL contains unexpanded template variables"
    try:
        parsed = urlparse(url)
        if not parsed.hostname:
            return False, "REDIS_URL is missing a valid hostname"
        if is_production:
            # Reject empty credentials pattern redis://:@host or redis://:
            if "@" in parsed.netloc:
                user_pass = parsed.netloc.split("@", 1)[0]
                if ":" in user_pass:
                    _, pwd = user_pass.split(":", 1)
                    if not pwd:
                        return False, "Production REDIS_URL contains empty password (redis://:@...)"
                elif not user_pass:
                    return False, "Production REDIS_URL contains empty auth credentials"
            if not parsed.password:
                return False, "Production REDIS_URL requires authentication password"
        return True, "Valid REDIS_URL"
    except Exception as exc:
        return False, f"Malformed REDIS_URL: {exc}"


def sanitize_redis_url(url: str | None) -> str:
    """Redact password from Redis URL for safe logging and diagnostics."""
    if not url:
        return "none"
    try:
        parsed = urlparse(url)
        if parsed.password:
            user = parsed.username or ""
            host = parsed.hostname or ""
            port = f":{parsed.port}" if parsed.port else ""
            path = parsed.path or ""
            scheme = parsed.scheme or "redis"
            return f"{scheme}://{user}:***@{host}{port}{path}"
        return url
    except Exception:
        return "<sanitized-redis-url>"


class RateLimiter(Protocol):
    async def hit(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        """Record a request. Returns (allowed, seconds until window frees up)."""
        ...


class FailClosedRateLimiter:
    """Fail-closed limiter used in production when Redis is missing, misconfigured, or unreachable."""

    def __init__(self, reason: str = "Production rate limiting fail-closed") -> None:
        self.reason = reason

    async def hit(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        logger.error(f"Rate limit fail-closed in production: {self.reason}")
        return False, max(1, window)

    def hit_sync(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        logger.error(f"Rate limit fail-closed in production (sync): {self.reason}")
        return False, max(1, window)


class FixedWindowCounter:
    """Thread-safe in-memory sliding-window counter for development and single-replica test mode."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], list[float]] = defaultdict(list)
        self._lock = Lock()

    def hit(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            timestamps = self._hits[key]
            # Drop expired entries so the dict does not grow without bound.
            timestamps[:] = [value for value in timestamps if value > cutoff]
            if len(timestamps) >= limit:
                return False, max(1, int(window - (now - timestamps[0])))
            timestamps.append(now)
            if not timestamps:
                del self._hits[key]
            return True, 0

    async def hit_async(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        return self.hit(key, limit=limit, window=window)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RedisRateLimiter:
    """Production-safe Redis-backed atomic sliding-window rate limiter."""

    def __init__(self, redis_url: str) -> None:
        self.redis_url = redis_url
        self._memory_fallback = FixedWindowCounter()
        self._client: Any = None
        self._script: Any = None
        self._lock = asyncio.Lock()

    async def get_client(self):
        if self._client is None:
            async with self._lock:
                if self._client is None:
                    import redis.asyncio as aioredis

                    # aioredis supports redis://, rediss:// (TLS), and unix://
                    self._client = aioredis.from_url(
                        self.redis_url,
                        decode_responses=True,
                        socket_timeout=2.0,
                        socket_connect_timeout=2.0,
                    )
                    self._script = self._client.register_script(LUA_RATE_LIMIT_SCRIPT)
        return self._client

    async def hit(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        client_ip, scope = key
        redis_key = f"rate_limit:{scope}:{client_ip}"
        now = time.time()
        member = f"{now}:{uuid.uuid4().hex}"
        is_prod = str(getattr(settings, "app_env", "development")).casefold() == "production"

        try:
            client = await self.get_client()
            if self._script is None:
                self._script = client.register_script(LUA_RATE_LIMIT_SCRIPT)

            result = await self._script(
                keys=[redis_key],
                args=[now, window, limit, member],
            )
            # result is [allowed (1 or 0), retry_after (int), count (int)]
            allowed = bool(result[0] == 1)
            retry_after = int(result[1])
            return allowed, retry_after
        except Exception as exc:
            sanitized = sanitize_redis_url(self.redis_url)
            if is_prod:
                logger.error(
                    f"Redis rate limit connection error in production ({sanitized}): {type(exc).__name__}: {exc}. Failing closed."
                )
                # Production fails closed: block request to prevent unmetered brute-force traffic
                return False, max(1, window)
            else:
                logger.warning(
                    f"Redis rate limit error in development ({sanitized}): {type(exc).__name__}: {exc}. Using memory fallback."
                )
                return self._memory_fallback.hit(key, limit=limit, window=window)

    async def ping(self) -> bool:
        """Verify live connectivity to Redis."""
        client = await self.get_client()
        return bool(await client.ping())

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
            self._script = None


_memory_limiter = FixedWindowCounter()
_redis_limiter: RedisRateLimiter | None = None


def get_rate_limiter() -> RateLimiter | FixedWindowCounter | FailClosedRateLimiter:
    backend = str(getattr(settings, "rate_limit_backend", "auto")).casefold()
    redis_url = getattr(settings, "redis_url", None)
    is_prod = str(getattr(settings, "app_env", "development")).casefold() == "production"

    if is_prod:
        if backend != "redis" or not redis_url:
            return FailClosedRateLimiter("APP_ENV=production requires RATE_LIMIT_BACKEND=redis and valid REDIS_URL")
        valid, reason = validate_redis_url(redis_url, is_production=True)
        if not valid:
            return FailClosedRateLimiter(f"Invalid production REDIS_URL: {reason}")
        global _redis_limiter
        if _redis_limiter is None:
            _redis_limiter = RedisRateLimiter(redis_url)
        return _redis_limiter

    if backend == "redis" or (backend == "auto" and redis_url):
        if redis_url:
            valid, _ = validate_redis_url(redis_url, is_production=False)
            if valid:
                if _redis_limiter is None:
                    _redis_limiter = RedisRateLimiter(redis_url)
                return _redis_limiter

    return _memory_limiter


# Retain alias for existing synchronous unit tests
_counter = _memory_limiter


def client_key(request: Request) -> str:
    """Identify the caller.

    X-Forwarded-For is only trusted when the deployment says it sits behind a
    proxy; otherwise a client could spoof the header and evade the limit.
    """
    if settings.security_trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def check_redis_health() -> dict[str, Any]:
    """Check Redis health for diagnostics without leaking credentials."""
    redis_url = getattr(settings, "redis_url", None)
    is_prod = str(getattr(settings, "app_env", "development")).casefold() == "production"
    backend = str(getattr(settings, "rate_limit_backend", "auto")).casefold()
    sanitized = sanitize_redis_url(redis_url)

    if is_prod:
        if backend != "redis":
            return {"backend": backend, "ready": False, "url": sanitized, "error": "RATE_LIMIT_BACKEND must be redis in production"}
        if not redis_url:
            return {"backend": "redis", "ready": False, "url": "none", "error": "REDIS_URL is missing in production"}
        valid, reason = validate_redis_url(redis_url, is_production=True)
        if not valid:
            return {"backend": "redis", "ready": False, "url": sanitized, "error": reason}

    if not redis_url:
        return {"backend": "memory", "ready": True, "url": "none"}

    try:
        limiter = get_rate_limiter()
        if isinstance(limiter, RedisRateLimiter):
            pong = await limiter.ping()
            return {"backend": "redis", "ready": pong, "url": sanitized}
        elif isinstance(limiter, FailClosedRateLimiter):
            return {"backend": "redis", "ready": False, "url": sanitized, "error": limiter.reason}
        return {"backend": "memory", "ready": True, "url": sanitized}
    except Exception as exc:
        return {"backend": "redis", "ready": False, "url": sanitized, "error": f"{type(exc).__name__}: {exc}"}


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if not settings.rate_limit_enabled:
            return await call_next(request)

        path = request.url.path
        # Health probes and readiness checks must not be blocked by rate limiting
        if path in ("/health", "/health/live", "/health/ready") or path.startswith("/health/"):
            return await call_next(request)

        sensitive = any(path.endswith(suffix) for suffix in SENSITIVE_SUFFIXES)
        limit = (
            settings.rate_limit_auth_requests if sensitive else settings.rate_limit_requests
        )
        window = settings.rate_limit_window_seconds

        limiter = get_rate_limiter()
        key = (client_key(request), "auth" if sensitive else "general")

        if isinstance(limiter, RedisRateLimiter):
            allowed, retry_after = await limiter.hit(key, limit=limit, window=window)
        else:
            allowed, retry_after = limiter.hit(key, limit=limit, window=window)

        if not allowed:
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
        return await call_next(request)
