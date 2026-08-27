from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.diligence import DataRoomStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DataRoomCreate(BaseModel):
    matter_id: UUID
    name: str = Field(min_length=2, max_length=350)


class DataRoomRead(ORMModel):
    id: UUID
    organization_id: UUID
    matter_id: UUID
    name: str
    status: DataRoomStatus
    summary_json: dict
    metadata_json: dict
    created_at: datetime


class DataRoomDocumentIngest(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1, max_length=2_000_000)


class DataRoomDocumentRead(ORMModel):
    id: UUID
    room_id: UUID
    matter_id: UUID
    filename: str
    sha256: str
    content_text: str | None
    language: str | None
    red_flags_json: list
    findings_count: int
    metadata_json: dict
    created_at: datetime


class DataRoomQaRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    allow_remote: bool = False
    output_language: str = "en"


class DataRoomQaRead(BaseModel):
    mode: str
    answer: str
    ai_run_id: UUID | None = None
    verification_status: str | None = None
    sources: list[dict] = Field(default_factory=list)
    note: str | None = None


class RedFlagRefreshResult(BaseModel):
    room_id: UUID
    document_count: int
    flag_count: int
