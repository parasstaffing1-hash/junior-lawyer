from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.transcripts import (
    DesignationCreate,
    DesignationRead,
    TranscriptCreate,
    TranscriptDetail,
    TranscriptParseRequest,
    TranscriptParseResult,
    TranscriptRead,
    TranscriptSummaryRequest,
    WitnessOutlineRequest,
)
from app.services.evidence import transcripts as service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/evidence/transcripts", tags=["transcript-intelligence"])


@router.post("", response_model=TranscriptDetail, status_code=status.HTTP_201_CREATED)
async def create_transcript(
    payload: TranscriptCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_transcript(
        db,
        actor,
        matter_id=payload.matter_id,
        title=payload.title,
        transcript_text=payload.transcript_text,
        language=payload.language,
        format=payload.format,
        segments=[seg.model_dump() for seg in payload.segments] if payload.segments else None,
        duration_seconds=payload.duration_seconds,
        source_document_id=payload.source_document_id,
    )


@router.post("/parse", response_model=TranscriptParseResult)
async def parse_transcript(payload: TranscriptParseRequest):
    """Parses SRT/VTT into timed segments without persisting anything —
    useful for previewing before a create."""
    segments = service.parse_transcript(payload.text, payload.format)
    return TranscriptParseResult(segment_count=len(segments), segments=segments)


@router.get("", response_model=list[TranscriptRead])
async def list_transcripts(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_transcripts(db, actor, matter_id)


@router.get("/{transcript_id}", response_model=TranscriptDetail)
async def get_transcript(
    transcript_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_transcript(db, actor, transcript_id)


@router.post("/{transcript_id}/summarize", response_model=TranscriptDetail)
async def summarize_transcript(
    transcript_id: UUID,
    payload: TranscriptSummaryRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Writes the summary (model or deterministic outline) onto the row."""
    return await service.summarize(
        db,
        actor,
        transcript_id,
        allow_remote=payload.allow_remote,
        output_language=payload.output_language,
    )


@router.post("/{transcript_id}/witness-outline", response_model=dict)
async def witness_outline(
    transcript_id: UUID,
    payload: WitnessOutlineRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Builds an examination outline from this witness's passages in the
    transcript, optionally persisting the questions to the witness drawer."""
    return await service.build_witness_outline(
        db,
        actor,
        transcript_id,
        witness_id=payload.witness_id,
        persist_questions=payload.persist_questions,
    )


@router.get("/{transcript_id}/designations", response_model=list[DesignationRead])
async def list_designations(
    transcript_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_designations(db, actor, transcript_id)


@router.post("/{transcript_id}/designations", response_model=DesignationRead)
async def create_designation(
    transcript_id: UUID,
    payload: DesignationCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.designate(
        db,
        actor,
        transcript_id,
        label=payload.label,
        reason=payload.reason,
        segment_ids=payload.segment_ids,
        status=payload.status,
    )
