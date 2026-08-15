from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.ediscovery import DiscoveryFinding
from app.schemas.ediscovery import (
    CodingDecisionRead,
    CodingRequest,
    DiscoveryBatchCreate,
    DiscoveryBatchRead,
    DiscoveryDocumentRead,
    DiscoveryFindingRead,
    DiscoveryIngestRequest,
    ReviewQueueCreate,
    ReviewQueueRead,
    ValidationRequest,
)
from app.services.ediscovery import service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(tags=["ediscovery"])


@router.post("/matters/{matter_id}/discovery/batches", response_model=DiscoveryBatchRead)
async def create_discovery_batch(
    matter_id: UUID,
    payload: DiscoveryBatchCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> DiscoveryBatchRead:
    return await service.create_batch(
        db, actor, matter_id, name=payload.name, source_description=payload.source_description
    )


@router.get("/matters/{matter_id}/discovery/batches", response_model=list[DiscoveryBatchRead])
async def list_discovery_batches(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[DiscoveryBatchRead]:
    return await service.list_batches(db, actor, matter_id)


@router.post(
    "/matters/{matter_id}/discovery/batches/{batch_id}/items",
    response_model=DiscoveryDocumentRead,
)
async def ingest_discovery_item(
    matter_id: UUID,
    batch_id: UUID,
    payload: DiscoveryIngestRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> DiscoveryDocumentRead:
    return await service.ingest_item(
        db,
        actor,
        batch_id,
        filename=payload.filename,
        content=payload.content,
        source_path=payload.source_path,
        mime_type=payload.mime_type,
        is_email=payload.is_email,
        email_message_id=payload.email_message_id,
        email_thread_id=payload.email_thread_id,
        email_subject=payload.email_subject,
        email_from=payload.email_from,
        email_to=payload.email_to,
        email_date=payload.email_date,
    )


@router.post(
    "/matters/{matter_id}/discovery/batches/{batch_id}/complete",
    response_model=DiscoveryBatchRead,
)
async def complete_discovery_batch(
    matter_id: UUID,
    batch_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> DiscoveryBatchRead:
    return await service.complete_batch(db, actor, batch_id)


@router.get(
    "/matters/{matter_id}/discovery/documents",
    response_model=list[DiscoveryDocumentRead],
)
async def list_discovery_documents(
    matter_id: UUID,
    limit: int = Query(200, ge=1, le=1000),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[DiscoveryDocumentRead]:
    return await service.list_documents(db, actor, matter_id, limit=limit)


@router.get(
    "/matters/{matter_id}/discovery/findings",
    response_model=list[DiscoveryFindingRead],
)
async def list_discovery_findings(
    matter_id: UUID,
    kind: str | None = Query(default=None),
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[DiscoveryFindingRead]:
    await service._ensure_matter(db, actor, matter_id)
    stmt = select(DiscoveryFinding).where(DiscoveryFinding.matter_id == matter_id)
    if kind:
        stmt = stmt.where(DiscoveryFinding.kind == kind)
    stmt = stmt.order_by(DiscoveryFinding.created_at.desc()).limit(500)
    return list((await db.scalars(stmt)).all())


@router.post(
    "/matters/{matter_id}/discovery/queues",
    response_model=ReviewQueueRead,
)
async def create_discovery_queue(
    matter_id: UUID,
    payload: ReviewQueueCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> ReviewQueueRead:
    return await service.create_review_queue(
        db,
        actor,
        matter_id,
        name=payload.name,
        assigned_to=payload.assigned_to,
        only_findings=payload.only_findings,
    )


@router.get(
    "/matters/{matter_id}/discovery/queues",
    response_model=list[ReviewQueueRead],
)
async def list_discovery_queues(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> list[ReviewQueueRead]:
    return await service.list_queues(db, actor, matter_id)


@router.post(
    "/matters/{matter_id}/discovery/queues/{queue_id}/documents/{document_id}/code",
    response_model=CodingDecisionRead,
)
async def code_discovery_document(
    matter_id: UUID,
    queue_id: UUID,
    document_id: UUID,
    payload: CodingRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> CodingDecisionRead:
    return await service.code_document(
        db,
        actor,
        queue_id,
        document_id,
        decision=payload.decision,
        rationale=payload.rationale,
        coded_by=payload.coded_by,
    )


@router.post("/matters/{matter_id}/discovery/validation")
async def discovery_validation_sample(
    matter_id: UUID,
    payload: ValidationRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await service.validation_sample(
        db, actor, matter_id, sample_size=payload.sample_size, batch_id=payload.batch_id
    )
