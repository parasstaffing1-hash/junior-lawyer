"""Fixed-window request rate limiting with optional Redis backend.

When rate_limit_backend=memory (default), counters live in this process's
memory.  That bounds credential stuffing against any single replica but is
not shared across replicas.

When rate_limit_backend=redis, counters live in Redis and are shared across
all API replicas.  If Redis is unavailable in this mode, the limiter FAILS
CLOSED: every request is rejected until Redis recovers.  This prevents an
attacker from bypassing limits by taking down Redis.

Authentication endpoints get a much tighter budget than ordinary traffic
because they are the ones worth guessing against.
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from threading import Lock
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings

logger = logging.getLogger(__name__)

# Paths where a wrong guess is worth making repeatedly.
SENSITIVE_SUFFIXES = (
    "/security/auth/login",
    "/security/bootstrap",
    "/portal/auth/login",
    "/portal/auth/activate",
)

# Per-endpoint tighter limits (overrides global for matching paths).
ENDPOINT_OVERRIDES: dict[str, tuple[int, int]] = {
    "/security/auth/login": (5, 60),       # 5 per minute
    "/portal/auth/login": (5, 60),         # 5 per minute
    "/portal/auth/activate": (5, 60),      # 5 per minute
    "/documents/upload": (20, 60),         # 20 per minute
    "/documents/reprocess": (10, 60),      # 10 per minute
    "/ai/": (30, 60),                      # 30 per minute for AI endpoints
}


def _validate_redis_url(url: str) -> bool:
    """Check that a Redis URL is well-formed."""
    if not url or not url.strip():
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("redis", "rediss") and bool(parsed.hostname)


class FixedWindowCounter:
    """In-memory fixed-window counter. Per-process only."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], list[float]] = defaultdict(list)
        self._lock = Lock()

    def hit(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        """Record a request. Returns (allowed, seconds until the window frees up)."""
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


class RedisFixedWindowCounter:
    """Redis-backed fixed-window counter. Shared across all replicas."""

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._client = None
        self._healthy = True

    def _get_client(self):
        """Lazy-initialize the Redis connection."""
        if self._client is None:
            try:
                import redis.asyncio as aioredis
                self._client = aioredis.from_url(
                    self._redis_url,
                    socket_connect_timeout=3,
                    socket_timeout=3,
                    retry_on_timeout=False,
                )
            except Exception as exc:
                logger.error("Failed to create Redis client: %s", exc)
                self._healthy = False
                raise
        return self._client

    async def hit(self, key: tuple[str, str], *, limit: int, window: int) -> tuple[bool, int]:
        """Record a request in Redis. Returns (allowed, retry_after_seconds)."""
        try:
            client = self._get_client()
            redis_key = f"rl:{key[0]}:{key[1]}"
            now = time.time()
            pipe = client.pipeline()
            pipe.zremrangebyscore(redis_key, 0, now - window)
            pipe.zadd(redis_key, {str(now): now})
            pipe.zcard(redis_key)
            pipe.expire(redis_key, window + 1)
            results = await pipe.execute()
            count = results[2]
            if count > limit:
                # Remove the request we just added since it's over limit.
                await client.zrem(redis_key, str(now))
                return False, max(1, window - int(now - (now - window)))
            self._healthy = True
            return True, 0
        except Exception as exc:
            self._healthy = False
            logger.error("Redis rate limit error: %s", exc)
            # FAIL CLOSED: reject the request when Redis is down in redis mode.
            raise

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None


# Global instances.
_memory_counter = FixedWindowCounter()
_redis_counter: RedisFixedWindowCounter | None = None


def _get_redis_counter() -> RedisFixedWindowCounter:
    global _redis_counter
    if _redis_counter is None:
        if not settings.rate_limit_redis_url or not _validate_redis_url(settings.rate_limit_redis_url):
            raise RuntimeError(
                "RATE_LIMIT_BACKEND=redis but REDIS_URL is missing or malformed. "
                "Set REDIS_URL or switch to RATE_LIMIT_BACKEND=memory."
            )
        _redis_counter = RedisFixedWindowCounter(settings.rate_limit_redis_url)
    return _redis_counter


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


def _resolve_limit(path: str) -> tuple[int, int, str]:
    """Resolve the rate limit for a given path.

    Returns (limit, window_seconds, bucket_label).
    """
    # Check per-endpoint overrides first.
    for prefix, (limit, window) in ENDPOINT_OVERRIDES.items():
        if prefix.endswith("/"):
            if path.startswith(prefix) or path == prefix.rstrip("/"):
                return limit, window, f"endpoint:{prefix}"
        elif path.endswith(prefix):
            return limit, window, f"endpoint:{prefix}"

    # Fall back to sensitive vs general.
    sensitive = any(path.endswith(suffix) for suffix in SENSITIVE_SUFFIXES)
    if sensitive:
        return settings.rate_limit_auth_requests, settings.rate_limit_window_seconds, "auth"
    return settings.rate_limit_requests, settings.rate_limit_window_seconds, "general"


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if not settings.rate_limit_enabled:
            return await call_next(request)

        path = request.url.path
        limit, window, bucket = _resolve_limit(path)
        key = (client_key(request), bucket)

        backend = settings.rate_limit_backend

        if backend == "redis":
            try:
                counter = _get_redis_counter()
                allowed, retry_after = await counter.hit(key, limit=limit, window=window)
            except Exception:
                # Redis unavailable in redis mode → FAIL CLOSED.
                return JSONResponse(
                    {"detail": "Service temporarily unavailable"},
                    status_code=503,
                    headers={"Retry-After": "30"},
                )
        else:
            allowed, retry_after = _memory_counter.hit(key, limit=limit, window=window)

        if not allowed:
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)
