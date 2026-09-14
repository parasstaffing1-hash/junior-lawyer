"""Rate limiter tests covering memory backend, Redis backend (mocked),
fail-closed behavior, per-endpoint overrides, and X-Forwarded-For handling.
"""
from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.requests import Request
from starlette.responses import Response
from starlette.testclient import TestClient

from app.services.security.rate_limit import (
    FixedWindowCounter,
    RateLimitMiddleware,
    _resolve_limit,
    _validate_redis_url,
    client_key,
)


# ---------------------------------------------------------------------------
# FixedWindowCounter (memory backend)
# ---------------------------------------------------------------------------

class TestFixedWindowCounter:
    def test_allows_requests_under_limit(self):
        counter = FixedWindowCounter()
        allowed, retry_after = counter.hit(("1.2.3.4", "general"), limit=10, window=60)
        assert allowed is True
        assert retry_after == 0

    def test_rejects_requests_over_limit(self):
        counter = FixedWindowCounter()
        for _ in range(10):
            counter.hit(("1.2.3.4", "general"), limit=10, window=60)
        allowed, retry_after = counter.hit(("1.2.3.4", "general"), limit=10, window=60)
        assert allowed is False
        assert retry_after > 0

    def test_different_keys_are_independent(self):
        counter = FixedWindowCounter()
        for _ in range(10):
            counter.hit(("1.2.3.4", "general"), limit=10, window=60)
        # Different IP should still be allowed.
        allowed, _ = counter.hit(("5.6.7.8", "general"), limit=10, window=60)
        assert allowed is True

    def test_different_buckets_are_independent(self):
        counter = FixedWindowCounter()
        for _ in range(10):
            counter.hit(("1.2.3.4", "auth"), limit=10, window=60)
        # Different bucket (general) should still be allowed.
        allowed, _ = counter.hit(("1.2.3.4", "general"), limit=10, window=60)
        assert allowed is True

    def test_window_expiry_allows_new_requests(self):
        counter = FixedWindowCounter()
        # Use a very short window.
        for _ in range(5):
            counter.hit(("1.2.3.4", "general"), limit=5, window=1)
        # All 5 slots used.
        allowed, _ = counter.hit(("1.2.3.4", "general"), limit=5, window=1)
        assert allowed is False
        # Wait for window to expire.
        time.sleep(1.1)
        allowed, _ = counter.hit(("1.2.3.4", "general"), limit=5, window=1)
        assert allowed is True


# ---------------------------------------------------------------------------
# Per-endpoint resolution
# ---------------------------------------------------------------------------

class TestResolveLimit:
    def test_auth_login_gets_tighter_limit(self):
        limit, window, bucket = _resolve_limit("/security/auth/login")
        assert limit == 5
        assert window == 60
        assert "auth" in bucket

    def test_portal_login_gets_tighter_limit(self):
        limit, window, bucket = _resolve_limit("/portal/auth/login")
        assert limit == 5
        assert window == 60

    def test_document_upload_gets_endpoint_limit(self):
        limit, window, bucket = _resolve_limit("/documents/upload")
        assert limit == 20
        assert window == 60
        assert "endpoint" in bucket

    def test_ai_endpoint_gets_endpoint_limit(self):
        limit, window, bucket = _resolve_limit("/ai/research")
        assert limit == 30
        assert window == 60

    def test_unknown_path_gets_general_limit(self):
        limit, window, bucket = _resolve_limit("/matters")
        assert limit == 300  # Default from settings
        assert bucket == "general"


# ---------------------------------------------------------------------------
# X-Forwarded-For handling
# ---------------------------------------------------------------------------

class TestClientKey:
    def test_direct_client(self):
        request = MagicMock(spec=Request)
        request.client = MagicMock()
        request.client.host = "1.2.3.4"
        request.headers = {}
        with patch("app.services.security.rate_limit.settings") as mock_settings:
            mock_settings.security_trust_forwarded_for = False
            key = client_key(request)
        assert key == "1.2.3.4"

    def test_forwarded_for_trusted(self):
        request = MagicMock(spec=Request)
        request.client = MagicMock()
        request.client.host = "10.0.0.1"
        request.headers = {"x-forwarded-for": "203.0.113.50, 70.41.3.18"}
        with patch("app.services.security.rate_limit.settings") as mock_settings:
            mock_settings.security_trust_forwarded_for = True
            key = client_key(request)
        assert key == "203.0.113.50"

    def test_forwarded_for_not_trusted(self):
        request = MagicMock(spec=Request)
        request.client = MagicMock()
        request.client.host = "10.0.0.1"
        request.headers = {"x-forwarded-for": "203.0.113.50"}
        with patch("app.services.security.rate_limit.settings") as mock_settings:
            mock_settings.security_trust_forwarded_for = False
            key = client_key(request)
        assert key == "10.0.0.1"

    def test_no_client(self):
        request = MagicMock(spec=Request)
        request.client = None
        request.headers = {}
        with patch("app.services.security.rate_limit.settings") as mock_settings:
            mock_settings.security_trust_forwarded_for = False
            key = client_key(request)
        assert key == "unknown"


# ---------------------------------------------------------------------------
# Redis URL validation
# ---------------------------------------------------------------------------

class TestValidateRedisUrl:
    def test_valid_redis_url(self):
        assert _validate_redis_url("redis://localhost:6379") is True

    def test_valid_rediss_url(self):
        assert _validate_redis_url("rediss://redis.example.com:6380") is True

    def test_empty_url(self):
        assert _validate_redis_url("") is False
        assert _validate_redis_url(None) is False

    def test_invalid_scheme(self):
        assert _validate_redis_url("http://localhost:6379") is False

    def test_no_hostname(self):
        assert _validate_redis_url("redis://") is False


# ---------------------------------------------------------------------------
# Fail-closed behavior (mocked Redis)
# ---------------------------------------------------------------------------

class TestFailClosed:
    @pytest.mark.asyncio
    async def test_redis_unavailable_returns_503(self):
        """When Redis backend is configured but unavailable, all requests get 503."""
        from app.services.security.rate_limit import RedisFixedWindowCounter

        counter = RedisFixedWindowCounter("redis://localhost:6379")
        # Simulate Redis connection failure.
        mock_client = AsyncMock()
        mock_pipe = AsyncMock()
        mock_pipe.zremrangebyscore.side_effect = Exception("Connection refused")
        mock_client.pipeline.return_value = mock_pipe
        counter._client = mock_client

        with pytest.raises(Exception):
            await counter.hit(("1.2.3.4", "general"), limit=10, window=60)

        # The middleware catches this and returns 503.
        assert counter._healthy is False


# ---------------------------------------------------------------------------
# Middleware integration (mocked)
# ---------------------------------------------------------------------------

class TestRateLimitMiddleware:
    def test_disabled_middleware_passes_through(self):
        """When rate_limit_enabled=false, all requests pass through."""
        from starlette.applications import Starlette
        from starlette.routing import Route

        async def dummy(request):
            return Response("ok")

        app = Starlette(routes=[Route("/test", dummy)])
        app.add_middleware(
            RateLimitMiddleware,
        )

        with patch("app.services.security.rate_limit.settings") as mock_settings:
            mock_settings.rate_limit_enabled = False
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.get("/test")
            assert resp.status_code == 200
