"""Production startup secret validation.

When enforce_production_secrets=true (or app_env=production), the application
refuses to start if critical secrets are missing or malformed.  This prevents
accidental deployment with default/empty credentials.
"""
from __future__ import annotations

import logging
import sys
from urllib.parse import urlparse

from app.core.config import settings

logger = logging.getLogger(__name__)


class StartupValidationError(Exception):
    """Raised when a critical production secret is missing or malformed."""


def validate_database_url(url: str) -> str | None:
    """Check DATABASE_URL is well-formed."""
    if not url or not url.strip():
        return "DATABASE_URL is empty"
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("postgresql+asyncpg", "postgresql", "sqlite+aiosqlite", "sqlite"):
            return f"DATABASE_URL has unexpected scheme: {parsed.scheme}"
    except Exception as exc:
        return f"DATABASE_URL is malformed: {exc}"
    return None


def validate_redis_url(url: str | None) -> str | None:
    """Check REDIS_URL is well-formed when provided."""
    if not url or not url.strip():
        return None  # Redis URL is optional unless backend=redis
    parsed = urlparse(url)
    if parsed.scheme not in ("redis", "rediss"):
        return f"REDIS_URL has unexpected scheme: {parsed.scheme}"
    if not parsed.hostname:
        return "REDIS_URL has no hostname"
    return None


def validate_secret(name: str, value: str | None, min_bytes: int = 16) -> str | None:
    """Check a secret is present and meets minimum length."""
    if not value or not value.strip():
        return f"{name} is empty"
    if len(value.strip()) < min_bytes:
        return f"{name} is too short (minimum {min_bytes} characters)"
    return None


def validate_production_config() -> list[str]:
    """Validate all production-critical configuration. Returns list of errors."""
    errors: list[str] = []

    if not settings.enforce_production_secrets and not settings.is_production:
        return errors

    logger.info("Running production startup validation...")

    # Database
    err = validate_database_url(settings.database_url)
    if err:
        errors.append(err)

    # Critical security secrets
    err = validate_secret("SECURITY_AUDIT_HMAC_KEY", settings.security_audit_hmac_key, min_bytes=32)
    if err:
        errors.append(err)

    err = validate_secret("SECURITY_PRIVACY_HASH_KEY", settings.security_privacy_hash_key, min_bytes=32)
    if err:
        errors.append(err)

    # Redis validation when backend=redis
    if settings.rate_limit_backend == "redis":
        err = validate_redis_url(settings.rate_limit_redis_url)
        if err:
            errors.append(err)
        elif not settings.rate_limit_redis_url:
            errors.append("RATE_LIMIT_BACKEND=redis but REDIS_URL is not set")

    # Cookie security in production
    if settings.is_production and not settings.security_cookie_secure:
        errors.append("SECURITY_COOKIE_SECURE must be true in production")

    # Auth enforcement in production
    if settings.is_production and not settings.security_enforce_auth:
        errors.append("SECURITY_ENFORCE_AUTH must be true in production")

    # Frontend origins must be non-empty in production
    if settings.is_production:
        if not settings.frontend_origins:
            errors.append("FRONTEND_ORIGINS is empty in production")
        elif isinstance(settings.frontend_origins, list):
            for origin in settings.frontend_origins:
                if origin.startswith("http://") and "localhost" not in origin:
                    errors.append(f"FRONTEND_ORIGINS contains insecure HTTP origin: {origin}")

    return errors


def run_startup_validation() -> None:
    """Run validation and exit if critical errors found."""
    errors = validate_production_config()
    if errors:
        for error in errors:
            logger.error("STARTUP VALIDATION FAILED: %s", error)
        logger.critical(
            "Application will not start with %d configuration errors. "
            "Fix the above issues or set ENFORCE_PRODUCTION_SECRETS=false for development.",
            len(errors),
        )
        sys.exit(1)
    elif settings.enforce_production_secrets or settings.is_production:
        logger.info("Production startup validation passed.")
