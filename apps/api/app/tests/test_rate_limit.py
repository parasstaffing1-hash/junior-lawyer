import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.security.rate_limit import (
    FixedWindowCounter,
    RedisRateLimiter,
    get_rate_limiter,
    sanitize_redis_url,
    SENSITIVE_SUFFIXES,
)
from app.services.deployment.readiness import evaluate_runtime_readiness
from app.core.config import Settings, settings


def test_allows_up_to_the_limit_then_refuses() -> None:
    counter = FixedWindowCounter()
    key = ("1.2.3.4", "auth")

    for _ in range(3):
        allowed, _ = counter.hit(key, limit=3, window=60)
        assert allowed

    allowed, retry_after = counter.hit(key, limit=3, window=60)
    assert not allowed
    assert retry_after >= 1


def test_limits_are_tracked_per_key() -> None:
    counter = FixedWindowCounter()
    assert counter.hit(("1.1.1.1", "auth"), limit=1, window=60)[0]
    assert not counter.hit(("1.1.1.1", "auth"), limit=1, window=60)[0]
    # A different caller, and the same caller on a different budget, are unaffected.
    assert counter.hit(("2.2.2.2", "auth"), limit=1, window=60)[0]
    assert counter.hit(("1.1.1.1", "general"), limit=1, window=60)[0]


def test_window_expiry_frees_the_budget() -> None:
    counter = FixedWindowCounter()
    key = ("1.2.3.4", "general")
    assert counter.hit(key, limit=1, window=60)[0]
    assert not counter.hit(key, limit=1, window=60)[0]
    # A zero-length window means every earlier hit is already expired.
    assert counter.hit(key, limit=1, window=0)[0]


@pytest.mark.asyncio
async def test_redis_rate_limiter_atomic_lua_execution():
    limiter = RedisRateLimiter("redis://localhost:6379/0")
    mock_client = AsyncMock()
    mock_script = AsyncMock()
    limiter._client = mock_client
    limiter._script = mock_script

    # Lua script returns [allowed=1, retry_after=0, count=1]
    mock_script.return_value = [1, 0, 1]

    allowed, retry_after = await limiter.hit(("10.0.0.1", "auth"), limit=5, window=60)
    assert allowed is True
    assert retry_after == 0
    assert mock_script.called
    call_args = mock_script.call_args
    assert call_args.kwargs["keys"] == ["rate_limit:auth:10.0.0.1"]
    # Check that member is a unique string
    member = call_args.kwargs["args"][3]
    assert ":" in member

    # When limit reached: Lua script returns [allowed=0, retry_after=42, count=5]
    mock_script.return_value = [0, 42, 5]
    blocked, retry_after = await limiter.hit(("10.0.0.1", "auth"), limit=5, window=60)
    assert blocked is False
    assert retry_after == 42


@pytest.mark.asyncio
async def test_redis_concurrent_requests_around_limit():
    limiter = RedisRateLimiter("redis://localhost:6379/0")
    mock_client = AsyncMock()
    
    current_count = 0
    lock = asyncio.Lock()

    async def mock_lua_exec(*args, **kwargs):
        nonlocal current_count
        async with lock:
            limit = kwargs["args"][2]
            if current_count < limit:
                current_count += 1
                return [1, 0, current_count]
            else:
                return [0, 60, current_count]

    limiter._client = mock_client
    limiter._script = mock_lua_exec

    # Launch 10 concurrent requests for a limit of 4
    tasks = [limiter.hit(("192.168.1.10", "auth"), limit=4, window=60) for _ in range(10)]
    results = await asyncio.gather(*tasks)

    allowed_count = sum(1 for allowed, _ in results if allowed)
    blocked_count = sum(1 for allowed, _ in results if not allowed)
    assert allowed_count == 4
    assert blocked_count == 6


@pytest.mark.asyncio
async def test_redis_connection_failure_in_production_fails_closed():
    limiter = RedisRateLimiter("redis://user:secret123@prod-redis.internal:6379/0")
    mock_script = AsyncMock()
    mock_script.side_effect = ConnectionError("Redis connection lost")
    limiter._client = AsyncMock()
    limiter._script = mock_script

    with patch.object(settings, "app_env", "production"):
        allowed, retry_after = await limiter.hit(("10.0.0.1", "auth"), limit=5, window=60)
        # Must fail closed in production
        assert allowed is False
        assert retry_after >= 1


@pytest.mark.asyncio
async def test_redis_connection_failure_in_dev_falls_back_to_memory():
    limiter = RedisRateLimiter("redis://localhost:6379/0")
    mock_script = AsyncMock()
    mock_script.side_effect = ConnectionError("Redis not running locally")
    limiter._client = AsyncMock()
    limiter._script = mock_script

    with patch.object(settings, "app_env", "development"):
        allowed, retry_after = await limiter.hit(("10.0.0.1", "general"), limit=5, window=60)
        # Development falls back to in-memory counter
        assert allowed is True
        assert retry_after == 0


def test_sanitize_redis_url_redacts_credentials():
    assert sanitize_redis_url("redis://:supersecret@redis.local:6379/0") == "redis://:***@redis.local:6379/0"
    assert sanitize_redis_url("rediss://user:mypassword@secure.redis.com:6380/1") == "rediss://user:***@secure.redis.com:6380/1"
    assert sanitize_redis_url("redis://localhost:6379/0") == "redis://localhost:6379/0"
    assert sanitize_redis_url(None) == "none"


def test_production_readiness_fails_when_redis_missing():
    prod_settings = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        security_enforce_auth=True,
        security_cookie_secure=True,
        security_audit_hmac_key="a" * 32,
        security_privacy_hash_key="b" * 32,
        background_jobs_enabled=True,
        structured_logging_enabled=True,
        frontend_origins=["https://legal.example.com"],
        storage_backend="s3",
        storage_s3_bucket="my-bucket",
        api_docs_enabled=False,
        rate_limit_backend="memory",  # Missing redis in prod!
        redis_url=None,
    )
    result = evaluate_runtime_readiness(prod_settings)
    assert result["ready"] is False
    rate_limit_check = next(c for c in result["checks"] if c["key"] == "rate_limit_backend")
    assert rate_limit_check["passed"] is False


def test_production_readiness_passes_with_valid_redis():
    prod_settings = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        security_enforce_auth=True,
        security_cookie_secure=True,
        security_audit_hmac_key="a" * 32,
        security_privacy_hash_key="b" * 32,
        background_jobs_enabled=True,
        structured_logging_enabled=True,
        frontend_origins=["https://legal.example.com"],
        storage_backend="s3",
        storage_s3_bucket="my-bucket",
        api_docs_enabled=False,
        rate_limit_backend="redis",
        redis_url="rediss://:mypass@redis.prod:6380/0",
    )
    result = evaluate_runtime_readiness(prod_settings)
    assert result["ready"] is True
    rate_limit_check = next(c for c in result["checks"] if c["key"] == "rate_limit_backend")
    redis_url_check = next(c for c in result["checks"] if c["key"] == "redis_url")
    assert rate_limit_check["passed"] is True
    assert redis_url_check["passed"] is True


def test_sensitive_suffixes_include_critical_auth_paths():
    assert "/security/auth/login" in SENSITIVE_SUFFIXES
    assert "/security/bootstrap" in SENSITIVE_SUFFIXES
    assert "/portal/login" in SENSITIVE_SUFFIXES
    assert "/portal/auth/login" in SENSITIVE_SUFFIXES
    assert "/portal/activate" in SENSITIVE_SUFFIXES
    assert "/security/auth/mfa/confirm" in SENSITIVE_SUFFIXES




def test_production_readiness_fails_without_a_storage_bucket():
    """S3 selected but no bucket named is not a ready deployment.

    This gate was briefly dropped, which let a production configuration pass
    readiness while every document write would fail at runtime. Naming the
    backend is not the same as naming the bucket.
    """
    prod_settings = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        security_enforce_auth=True,
        security_cookie_secure=True,
        security_audit_hmac_key="a" * 32,
        security_privacy_hash_key="b" * 32,
        background_jobs_enabled=True,
        structured_logging_enabled=True,
        frontend_origins=["https://legal.example.com"],
        storage_backend="s3",
        storage_s3_bucket=None,  # backend chosen, bucket never named
        api_docs_enabled=False,
        rate_limit_backend="redis",
        redis_url="rediss://:mypass@redis.prod:6380/0",
    )
    result = evaluate_runtime_readiness(prod_settings)
    bucket_check = next(c for c in result["checks"] if c["key"] == "storage_bucket")
    assert bucket_check["passed"] is False
    assert bucket_check["critical"] is True
    assert result["ready"] is False


@pytest.mark.asyncio
async def test_missing_redis_in_production_fails_closed(monkeypatch):
    """In production, missing REDIS_URL must fail closed, never silently falling back to memory."""
    from app.core.config import settings as live_settings
    from app.services.security import rate_limit as module

    monkeypatch.setattr(live_settings, "app_env", "production", raising=False)
    monkeypatch.setattr(live_settings, "redis_url", None, raising=False)
    monkeypatch.setattr(live_settings, "rate_limit_backend", "redis", raising=False)
    monkeypatch.setattr(module, "_redis_limiter", None, raising=False)

    limiter = module.get_rate_limiter()
    assert isinstance(limiter, module.FailClosedRateLimiter)
    allowed, retry_after = await limiter.hit(("1.2.3.4", "auth"), limit=5, window=60)
    assert allowed is False
    assert retry_after >= 1


@pytest.mark.asyncio
async def test_empty_password_in_production_redis_url_fails_closed(monkeypatch):
    """In production, empty Redis credentials must fail closed."""
    from app.core.config import settings as live_settings
    from app.services.security import rate_limit as module

    monkeypatch.setattr(live_settings, "app_env", "production", raising=False)
    monkeypatch.setattr(live_settings, "redis_url", "redis://:@redis:6379/0", raising=False)
    monkeypatch.setattr(live_settings, "rate_limit_backend", "redis", raising=False)
    monkeypatch.setattr(module, "_redis_limiter", None, raising=False)

    limiter = module.get_rate_limiter()
    assert isinstance(limiter, module.FailClosedRateLimiter)
    allowed, _ = await limiter.hit(("1.2.3.4", "auth"), limit=5, window=60)
    assert allowed is False


def test_production_readiness_rejects_empty_password_in_redis_url():
    prod_settings = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        security_enforce_auth=True,
        security_cookie_secure=True,
        security_audit_hmac_key="a" * 32,
        security_privacy_hash_key="b" * 32,
        background_jobs_enabled=True,
        structured_logging_enabled=True,
        frontend_origins=["https://legal.example.com"],
        storage_backend="s3",
        storage_s3_bucket="my-bucket",
        api_docs_enabled=False,
        rate_limit_backend="redis",
        redis_url="redis://:@redis:6379/0",  # Empty password!
    )
    result = evaluate_runtime_readiness(prod_settings)
    assert result["ready"] is False
    redis_check = next(c for c in result["checks"] if c["key"] == "redis_url")
    assert redis_check["passed"] is False


def test_production_readiness_rejects_unexpanded_variable_in_redis_url():
    prod_settings = Settings(
        app_env="production",
        debug=False,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        security_enforce_auth=True,
        security_cookie_secure=True,
        security_audit_hmac_key="a" * 32,
        security_privacy_hash_key="b" * 32,
        background_jobs_enabled=True,
        structured_logging_enabled=True,
        frontend_origins=["https://legal.example.com"],
        storage_backend="s3",
        storage_s3_bucket="my-bucket",
        api_docs_enabled=False,
        rate_limit_backend="redis",
        redis_url="redis://:${REDIS_PASSWORD}@redis:6379/0",  # Unexpanded variable!
    )
    result = evaluate_runtime_readiness(prod_settings)
    assert result["ready"] is False
    redis_check = next(c for c in result["checks"] if c["key"] == "redis_url")
    assert redis_check["passed"] is False


@pytest.mark.asyncio
async def test_health_ready_returns_503_on_redis_failure(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.config import settings as live_settings
    from app.services.security import rate_limit as module

    monkeypatch.setattr(live_settings, "app_env", "production", raising=False)
    monkeypatch.setattr(live_settings, "redis_url", "redis://:secret@unavailable-host:6379/0", raising=False)
    monkeypatch.setattr(live_settings, "rate_limit_backend", "redis", raising=False)
    monkeypatch.setattr(module, "_redis_limiter", None, raising=False)

    client = TestClient(app)
    response = client.get("/health/ready")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "not_ready"
    assert data["checks"]["redis"]["ready"] is False

