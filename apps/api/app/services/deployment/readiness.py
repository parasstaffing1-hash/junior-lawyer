from __future__ import annotations

import os
import re
from urllib.parse import urlparse

from app.db.url import prepare_database_url


def _is_https(value: str) -> bool:
    try:
        return urlparse(value).scheme.casefold() == "https"
    except Exception:
        return False


def evaluate_runtime_readiness(settings) -> dict:
    """Deterministic production readiness checklist; never reads secret values into output."""
    checks: list[dict] = []

    def add(key: str, passed: bool, message: str, *, critical: bool = True) -> None:
        checks.append({"key": key, "passed": bool(passed), "critical": critical, "message": message})

    add("production_env", str(settings.app_env).casefold() == "production", "APP_ENV must be production")
    add("debug_disabled", not bool(settings.debug), "DEBUG must be false")
    # Judge the normalised URL: a managed-Postgres string such as
    # postgres://…?sslmode=require is valid configuration and must not be
    # reported as a failed gate just because the provider spells it that way.
    add("postgresql", prepare_database_url(settings.database_url).url.startswith("postgresql+asyncpg://"), "Production database must use PostgreSQL + asyncpg")
    add("auth_enforced", bool(settings.security_enforce_auth), "Internal authentication enforcement must be enabled")
    add("secure_cookie", bool(settings.security_cookie_secure), "Internal session cookie must be Secure")
    add("audit_hmac", bool(settings.security_audit_hmac_key), "Security audit HMAC key must be configured")
    add("privacy_hash", bool(settings.security_privacy_hash_key), "Privacy hash key must be configured")
    add("background_jobs", bool(settings.background_jobs_enabled), "Background jobs should be enabled for production")
    add("structured_logs", bool(settings.structured_logging_enabled), "Structured logging should be enabled")
    add("https_origins", bool(settings.frontend_origins) and all(_is_https(str(x)) for x in settings.frontend_origins), "Every frontend origin must use HTTPS")
    add("storage_backend", str(settings.storage_backend).casefold() == "s3", "Production document storage should use S3-compatible object storage")
    add("storage_bucket", bool(settings.storage_s3_bucket) if str(settings.storage_backend).casefold() == "s3" else False, "Object-storage bucket must be configured")
    add("docs_disabled", not bool(settings.api_docs_enabled), "Interactive API docs should be disabled in production", critical=False)

    if str(settings.app_env).casefold() == "production":
        add("rate_limit_backend", str(getattr(settings, "rate_limit_backend", "auto")).casefold() == "redis", "Production rate limiting must use Redis backend (RATE_LIMIT_BACKEND=redis)")
        from app.services.security.rate_limit import validate_redis_url
        redis_url = getattr(settings, "redis_url", "") or ""
        valid_redis, redis_reason = validate_redis_url(redis_url, is_production=True)
        add("redis_url", valid_redis, f"Valid REDIS_URL required in production: {redis_reason}")
    else:
        backend = str(getattr(settings, "rate_limit_backend", "auto")).casefold()
        add("rate_limit_backend", backend in {"auto", "redis", "memory", "database"}, "RATE_LIMIT_BACKEND must be valid (auto, redis, memory, database)", critical=False)

    image_vars = ["POSTGRES_IMAGE", "REDIS_IMAGE", "ALPINE_IMAGE", "CADDY_IMAGE", "MINIO_IMAGE", "MINIO_MC_IMAGE"]
    for img_var in image_vars:
        img_val = os.environ.get(img_var, "")
        if img_val:
            is_moving = ":latest" in img_val or "@sha256:" not in img_val
            has_valid_sha = bool(re.search(r"@sha256:[a-fA-F0-9]{64}", img_val))
            passed = not is_moving and has_valid_sha
            add(
                f"image_digest_{img_var.lower()}",
                passed,
                f"{img_var} must be pinned by immutable sha256 digest (no moving tags/latest)",
                critical=True,
            )

    critical_failed = [row for row in checks if row["critical"] and not row["passed"]]
    return {
        "ready": not critical_failed,
        "checks": checks,
        "app_version": settings.app_version,
        "build_ref": settings.build_ref,
        "commit_ref": settings.commit_ref,
    }
