from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine
from app.services.documents.storage import check_storage_health

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


async def _check_redis() -> dict:
    """Ping Redis when rate_limit_backend=redis."""
    if settings.rate_limit_backend != "redis":
        return {"ready": True, "note": "not configured"}
    if not settings.rate_limit_redis_url:
        return {"ready": False, "error": "REDIS_URL not set"}
    try:
        import redis.asyncio as aioredis
        client = aioredis.from_url(
            settings.rate_limit_redis_url,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        pong = await client.ping()
        await client.aclose()
        return {"ready": bool(pong)}
    except Exception as exc:
        return {"ready": False, "error": type(exc).__name__}


@router.get("/health")
@router.get("/health/live")
async def health() -> dict[str, str | None]:
    """Lightweight liveness probe. No dependency checks."""
    return {
        "status": "ok",
        "service": "junior-lawyer-api",
        "version": settings.app_version,
        "build_ref": settings.build_ref,
        "commit_ref": settings.commit_ref,
    }


@router.get("/health/ready")
async def readiness(response: Response) -> dict:
    """Readiness probe. Checks all critical dependencies.

    Returns HTTP 503 when any required dependency is unhealthy.
    Never exposes secrets in the response.
    """
    checks: dict[str, dict] = {}

    # PostgreSQL
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        checks["database"] = {"ready": True}
    except Exception as exc:
        checks["database"] = {"ready": False, "error": type(exc).__name__}

    # Object storage
    storage = await asyncio.to_thread(check_storage_health)
    checks["storage"] = storage

    # Redis (only when configured as rate limit backend)
    if settings.rate_limit_backend == "redis":
        checks["redis"] = await _check_redis()

    ready = all(bool(row.get("ready")) for row in checks.values())
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if ready else "not_ready",
        "version": settings.app_version,
        "checks": checks,
    }
