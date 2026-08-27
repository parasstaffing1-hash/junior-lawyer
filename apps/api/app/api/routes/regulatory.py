from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.regulatory import (
    RegulatoryChangeRead,
    RegulatoryChangeRecord,
    RegulatoryChangeStatusUpdate,
    RegulatoryCheckResult,
    RegulatoryWatchCreate,
    RegulatoryWatchRead,
    RegulatoryWatchUpdate,
)
from app.services.legal_data import regulatory as service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/regulatory", tags=["regulatory-change-alerts"])


@router.post("/watches", response_model=RegulatoryWatchRead, status_code=status.HTTP_201_CREATED)
async def create_watch(
    payload: RegulatoryWatchCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_watch(
        db,
        actor,
        matter_id=payload.matter_id,
        source_kind=payload.source_kind,
        source_id=payload.source_id,
        label=payload.label,
    )


@router.get("/watches", response_model=list[RegulatoryWatchRead])
async def list_watches(
    matter_id: UUID | None = Query(default=None),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_watches(db, actor, matter_id=matter_id)


@router.patch("/watches/{watch_id}", response_model=RegulatoryWatchRead)
async def update_watch(
    watch_id: UUID,
    payload: RegulatoryWatchUpdate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_watch_status(db, actor, watch_id, status=payload.status)


@router.post("/watches/{watch_id}/record", response_model=RegulatoryChangeRead)
async def record_change(
    watch_id: UUID,
    payload: RegulatoryChangeRecord,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Records a change a lawyer observed — a notification, a Gazette
    amendment, a new judgment. Deduped per summary."""
    return await service.record_change(
        db,
        actor,
        watch_id,
        change_kind=payload.change_kind,
        summary=payload.summary,
        detail_text=payload.detail_text,
        severity=payload.severity,
        detected_on=payload.detected_on,
    )


@router.post("/check", response_model=RegulatoryCheckResult)
async def check_watches(
    matter_id: UUID | None = Query(default=None),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Scans the legal-data diff sources and materialises new changes for
    active statute watches. Judgment and notification watches are filled by
    recorded changes — no open feed exists for them."""
    return await service.check_watches(db, actor, matter_id=matter_id)


@router.get("/changes", response_model=list[RegulatoryChangeRead])
async def list_changes(
    matter_id: UUID | None = Query(default=None),
    watch_id: UUID | None = Query(default=None),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_changes(db, actor, matter_id=matter_id, watch_id=watch_id)


@router.patch("/changes/{change_id}", response_model=RegulatoryChangeRead)
async def update_change(
    change_id: UUID,
    payload: RegulatoryChangeStatusUpdate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.update_change_status(db, actor, change_id, status=payload.status)
