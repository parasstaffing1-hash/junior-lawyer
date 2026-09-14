"""Tests for production startup validation."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.core.startup_validation import (
    StartupValidationError,
    validate_database_url,
    validate_production_config,
    validate_redis_url,
    validate_secret,
)


class TestValidateDatabaseUrl:
    def test_valid_postgresql_asyncpg(self):
        assert validate_database_url("postgresql+asyncpg://user:pass@host/db") is None

    def test_valid_sqlite(self):
        assert validate_database_url("sqlite+aiosqlite:///./test.db") is None

    def test_empty_url(self):
        err = validate_database_url("")
        assert err is not None
        assert "empty" in err

    def test_none_url(self):
        err = validate_database_url(None)
        assert err is not None

    def test_bad_scheme(self):
        err = validate_database_url("mysql://user:pass@host/db")
        assert err is not None
        assert "unexpected scheme" in err


class TestValidateRedisUrl:
    def test_valid_redis(self):
        assert validate_redis_url("redis://localhost:6379") is None

    def test_empty_is_ok(self):
        """Empty Redis URL is OK unless backend=redis."""
        assert validate_redis_url("") is None
        assert validate_redis_url(None) is None

    def test_bad_scheme(self):
        err = validate_redis_url("http://localhost:6379")
        assert err is not None
        assert "unexpected scheme" in err

    def test_no_hostname(self):
        err = validate_redis_url("redis://")
        assert err is not None
        assert "no hostname" in err


class TestValidateSecret:
    def test_valid_secret(self):
        assert validate_secret("TEST_KEY", "a" * 32) is None

    def test_empty_secret(self):
        err = validate_secret("TEST_KEY", None)
        assert err is not None
        assert "empty" in err

    def test_whitespace_only(self):
        err = validate_secret("TEST_KEY", "   ")
        assert err is not None

    def test_too_short(self):
        err = validate_secret("TEST_KEY", "short", min_bytes=32)
        assert err is not None
        assert "too short" in err


class TestValidateProductionConfig:
    def test_development_mode_skips_validation(self):
        """In development mode with enforce_production_secrets=false, no errors."""
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = False
            mock.is_production = False
            errors = validate_production_config()
            assert errors == []

    def test_production_missing_hmac_key(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = None
            mock.security_privacy_hash_key = "a" * 32
            mock.rate_limit_backend = "memory"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = True
            mock.security_enforce_auth = True
            mock.frontend_origins = ["https://example.com"]
            errors = validate_production_config()
            assert any("SECURITY_AUDIT_HMAC_KEY" in e for e in errors)

    def test_production_missing_privacy_key(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = "a" * 32
            mock.security_privacy_hash_key = None
            mock.rate_limit_backend = "memory"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = True
            mock.security_enforce_auth = True
            mock.frontend_origins = ["https://example.com"]
            errors = validate_production_config()
            assert any("SECURITY_PRIVACY_HASH_KEY" in e for e in errors)

    def test_production_insecure_cookie(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = "a" * 32
            mock.security_privacy_hash_key = "a" * 32
            mock.rate_limit_backend = "memory"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = False
            mock.security_enforce_auth = True
            mock.frontend_origins = ["https://example.com"]
            errors = validate_production_config()
            assert any("COOKIE_SECURE" in e for e in errors)

    def test_production_missing_auth(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = "a" * 32
            mock.security_privacy_hash_key = "a" * 32
            mock.rate_limit_backend = "memory"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = True
            mock.security_enforce_auth = False
            mock.frontend_origins = ["https://example.com"]
            errors = validate_production_config()
            assert any("ENFORCE_AUTH" in e for e in errors)

    def test_production_empty_origins(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = "a" * 32
            mock.security_privacy_hash_key = "a" * 32
            mock.rate_limit_backend = "memory"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = True
            mock.security_enforce_auth = True
            mock.frontend_origins = []
            errors = validate_production_config()
            assert any("FRONTEND_ORIGINS" in e for e in errors)

    def test_production_http_origin_warning(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = "a" * 32
            mock.security_privacy_hash_key = "a" * 32
            mock.rate_limit_backend = "memory"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = True
            mock.security_enforce_auth = True
            mock.frontend_origins = ["http://insecure.example.com"]
            errors = validate_production_config()
            assert any("insecure HTTP" in e for e in errors)

    def test_redis_backend_missing_url(self):
        with patch("app.core.startup_validation.settings") as mock:
            mock.enforce_production_secrets = True
            mock.is_production = True
            mock.database_url = "postgresql+asyncpg://user:pass@host/db"
            mock.security_audit_hmac_key = "a" * 32
            mock.security_privacy_hash_key = "a" * 32
            mock.rate_limit_backend = "redis"
            mock.rate_limit_redis_url = None
            mock.security_cookie_secure = True
            mock.security_enforce_auth = True
            mock.frontend_origins = ["https://example.com"]
            errors = validate_production_config()
            assert any("REDIS_URL" in e for e in errors)
