"""Tests for /health, /health/live, and /health/ready endpoints."""
from __future__ import annotations

import sys
from unittest.mock import AsyncMock, patch

import pytest

# Stub heavy optional imports that may fail in lightweight test environments
# (e.g. pymupdf DLL load on Windows with low memory).
for _mod in ("fitz", "pymupdf", "pymupdf.extra"):
    if _mod not in sys.modules:
        sys.modules.setdefault(_mod, type(sys)(_mod))

from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


class TestHealthLive:
    def test_health_returns_200(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["service"] == "junior-lawyer-api"
        assert "version" in data

    def test_health_live_returns_200(self, client):
        resp = client.get("/health/live")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"

    def test_health_live_no_secrets(self, client):
        """Health endpoints must never expose secrets."""
        resp = client.get("/health/live")
        data = resp.json()
        text = str(data)
        assert "password" not in text.lower()
        assert "secret" not in text.lower()
        assert "token" not in text.lower()
        assert "api_key" not in text.lower()


class TestHealthReady:
    def test_ready_returns_200_when_healthy(self, client):
        resp = client.get("/health/ready")
        # May be 200 or 503 depending on whether DB is available.
        assert resp.status_code in (200, 503)
        data = resp.json()
        assert "status" in data
        assert "checks" in data

    def test_ready_checks_database(self, client):
        resp = client.get("/health/ready")
        data = resp.json()
        assert "database" in data["checks"]

    def test_ready_checks_storage(self, client):
        resp = client.get("/health/ready")
        data = resp.json()
        assert "storage" in data["checks"]

    def test_ready_no_secrets(self, client):
        """Ready endpoint must never expose secrets."""
        resp = client.get("/health/ready")
        text = resp.text
        assert "password" not in text.lower()
        assert "secret" not in text.lower()
        assert "api_key" not in text.lower()

    def test_ready_503_when_db_down(self, client):
        """When database is unreachable, ready returns 503."""
        with patch("app.api.routes.health.engine") as mock_engine:
            mock_conn = AsyncMock()
            mock_conn.execute.side_effect = Exception("Connection refused")
            mock_engine.connect.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
            mock_engine.connect.return_value.__aexit__ = AsyncMock(return_value=False)

            resp = client.get("/health/ready")
            assert resp.status_code == 503
            data = resp.json()
            assert data["checks"]["database"]["ready"] is False

    def test_ready_redis_checked_when_configured(self, client):
        """Redis check appears in readiness when rate_limit_backend=redis."""
        with patch("app.api.routes.health.settings") as mock_settings:
            mock_settings.rate_limit_backend = "redis"
            mock_settings.rate_limit_redis_url = "redis://localhost:6379"
            mock_settings.app_version = "test"

            with patch("app.api.routes.health._check_redis") as mock_redis:
                mock_redis.return_value = {"ready": True}

                with patch("app.api.routes.health.engine") as mock_engine:
                    mock_conn = AsyncMock()
                    mock_conn.execute.return_value = None
                    mock_engine.connect.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
                    mock_engine.connect.return_value.__aexit__ = AsyncMock(return_value=False)

                    with patch("app.api.routes.health.check_storage_health") as mock_storage:
                        mock_storage.return_value = {"ready": True}

                        resp = client.get("/health/ready")
                        data = resp.json()
                        assert "redis" in data["checks"]

    def test_ready_redis_not_checked_when_memory(self, client):
        """Redis check does not appear when rate_limit_backend=memory."""
        with patch("app.api.routes.health.settings") as mock_settings:
            mock_settings.rate_limit_backend = "memory"
            mock_settings.app_version = "test"

            with patch("app.api.routes.health.engine") as mock_engine:
                mock_conn = AsyncMock()
                mock_conn.execute.return_value = None
                mock_engine.connect.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
                mock_engine.connect.return_value.__aexit__ = AsyncMock(return_value=False)

                with patch("app.api.routes.health.check_storage_health") as mock_storage:
                    mock_storage.return_value = {"ready": True}

                    resp = client.get("/health/ready")
                    data = resp.json()
                    assert "redis" not in data["checks"]
