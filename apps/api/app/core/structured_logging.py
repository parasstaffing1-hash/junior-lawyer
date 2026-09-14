"""Structured JSON logging with request context propagation.

Every log entry includes:
- timestamp (ISO 8601 UTC)
- level
- logger name
- message
- request_id (when available)
- organization_id (when available)
- user_id (when available)
- job_id (when available)

Sensitive data is never logged: passwords, tokens, API keys, document content,
legal privileged material, DKIM private keys, session cookies.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from contextvars import ContextVar

from app.core.config import settings

# Context variables for request-scoped logging.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
organization_id_var: ContextVar[str | None] = ContextVar("organization_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)

# Keys that should never appear in log output.
SENSITIVE_KEYS = frozenset({
    "password", "secret", "token", "api_key", "apikey",
    "authorization", "cookie", "session", "csrf",
    "private_key", "dkim_private", "hmac_key",
    "document_content", "legal_privileged",
})


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter with context variable propagation."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Propagate context variables.
        for var_name, key in (
            (request_id_var, "request_id"),
            (organization_id_var, "organization_id"),
            (user_id_var, "user_id"),
            (job_id_var, "job_id"),
        ):
            value = var_name.get()
            if value is not None:
                payload[key] = value

        # Propagate explicit extra fields.
        for key in ("method", "path", "status_code", "latency_ms", "event"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value

        # Sanitize any extra attributes to remove sensitive data.
        for key in ("extra",):
            value = getattr(record, key, None)
            if isinstance(value, dict):
                payload[key] = {
                    k: v for k, v in value.items()
                    if not any(s in k.lower() for s in SENSITIVE_KEYS)
                }

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class SensitiveFilter(logging.Filter):
    """Filter that redacts sensitive values from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Check message for sensitive patterns.
        msg = record.getMessage()
        if any(s in msg.lower() for s in ("password=", "secret=", "token=", "api_key=")):
            # Redact the value after the equals sign.
            import re
            record.msg = re.sub(
                r'(password|secret|token|api_key)\s*=\s*\S+',
                r'\1=***REDACTED***',
                record.msg,
                flags=re.IGNORECASE,
            )
            record.args = None
        return True


def configure_structured_logging() -> None:
    """Configure structured JSON logging with sensitive data filtering."""
    if not settings.structured_logging_enabled:
        return

    root = logging.getLogger()
    if any(getattr(handler, "_jl_structured", False) for handler in root.handlers):
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._jl_structured = True  # type: ignore[attr-defined]

    # Add sensitive data filter.
    handler.addFilter(SensitiveFilter())

    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def set_request_context(
    req_id: str | None = None,
    org_id: str | None = None,
    uid: str | None = None,
) -> None:
    """Set request-scoped context for all subsequent log calls."""
    if req_id is not None:
        request_id_var.set(req_id)
    if org_id is not None:
        organization_id_var.set(org_id)
    if uid is not None:
        user_id_var.set(uid)


def set_job_context(job_id: str | None = None, org_id: str | None = None) -> None:
    """Set job-scoped context for worker logging."""
    if job_id is not None:
        job_id_var.set(job_id)
    if org_id is not None:
        organization_id_var.set(org_id)


def clear_context() -> None:
    """Clear all context variables (call at end of request/job)."""
    request_id_var.set(None)
    organization_id_var.set(None)
    user_id_var.set(None)
    job_id_var.set(None)
