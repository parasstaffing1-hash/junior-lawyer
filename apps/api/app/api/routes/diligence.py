from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.diligence import (
    DataRoomCreate,
    DataRoomDocumentIngest,
    DataRoomDocumentRead,
    DataRoomQaRead,
    DataRoomQaRequest,
    DataRoomRead,
    RedFlagRefreshResult,
)
from app.services.diligence import service
from app.services.security.context import ActorContext
from app.services.security.dependencies import require_actor

router = APIRouter(prefix="/diligence/rooms", tags=["due-diligence-data-room"])


@router.post("", response_model=DataRoomRead, status_code=status.HTTP_201_CREATED)
async def create_room(
    payload: DataRoomCreate,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.create_room(db, actor, matter_id=payload.matter_id, name=payload.name)


@router.get("", response_model=list[DataRoomRead])
async def list_rooms(
    matter_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_rooms(db, actor, matter_id)


@router.get("/{room_id}", response_model=DataRoomRead)
async def get_room(
    room_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_room(db, actor, room_id)


@router.post("/{room_id}/documents", response_model=DataRoomDocumentRead)
async def ingest_document(
    room_id: UUID,
    payload: DataRoomDocumentIngest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.ingest_document(
        db, actor, room_id, filename=payload.filename, content=payload.content
    )


@router.get("/{room_id}/documents", response_model=list[DataRoomDocumentRead])
async def list_documents(
    room_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_documents(db, actor, room_id)


@router.post("/{room_id}/red-flags", response_model=RedFlagRefreshResult)
async def refresh_red_flags(
    room_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Re-runs the deterministic red-flag pass over every document in the room."""
    return await service.refresh_red_flags(db, actor, room_id)


@router.get("/{room_id}/red-flags", response_model=dict)
async def list_red_flags(
    room_id: UUID,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    """Aggregated findings across the room, by document, for lawyer review."""
    room = await service.get_room(db, actor, room_id)
    documents = await service.list_documents(db, actor, room_id)
    return {
        "room_id": str(room.id),
        "summary": room.summary_json,
        "documents": [
            {
                "document_id": str(document.id),
                "filename": document.filename,
                "findings_count": document.findings_count,
                "flags": document.red_flags_json,
            }
            for document in documents
        ],
    }


@router.post("/{room_id}/qa", response_model=DataRoomQaRead)
async def room_qa(
    room_id: UUID,
    payload: DataRoomQaRequest,
    actor: ActorContext = Depends(require_actor),
    db: AsyncSession = Depends(get_db),
):
    return await service.room_qa(
        db,
        actor,
        room_id,
        question=payload.question,
        allow_remote=payload.allow_remote,
        output_language=payload.output_language,
    )
