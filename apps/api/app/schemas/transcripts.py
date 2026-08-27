from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.transcripts import DesignationStatus, TranscriptStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TranscriptSegmentIn(BaseModel):
    ordinal: int = Field(ge=0)
    start_ms: int | None = None
    end_ms: int | None = None
    speaker: str | None = None
    text: str = Field(min_length=1)


class TranscriptCreate(BaseModel):
    matter_id: UUID
    title: str = Field(min_length=2, max_length=350)
    language: str = "en"
    transcript_text: str = Field(min_length=1, max_length=2_000_000)
    format: Literal["srt", "vtt", "plain"] | None = None
    segments: list[TranscriptSegmentIn] | None = None
    duration_seconds: int | None = None
    source_document_id: UUID | None = None


class TranscriptSegmentRead(ORMModel):
    id: UUID
    transcript_id: UUID
    ordinal: int
    start_ms: int | None
    end_ms: int | None
    speaker: str | None
    text: str


class TranscriptRead(ORMModel):
    id: UUID
    matter_id: UUID
    organization_id: UUID
    title: str
    language: str
    duration_seconds: int | None
    source_document_id: UUID | None
    status: TranscriptStatus
    speaker_count: int
    summary_json: dict
    metadata_json: dict
    created_at: datetime
    updated_at: datetime


class TranscriptDetail(TranscriptRead):
    transcript_text: str
    segments: list[TranscriptSegmentRead] = Field(default_factory=list)


class TranscriptSummaryRequest(BaseModel):
    allow_remote: bool = False
    output_language: str = "en"


class TranscriptParseRequest(BaseModel):
    text: str = Field(min_length=1)
    format: Literal["srt", "vtt"] = "srt"


class TranscriptParseResult(BaseModel):
    segment_count: int
    segments: list[TranscriptSegmentIn]


class WitnessOutlineRequest(BaseModel):
    witness_id: UUID
    persist_questions: bool = False


class DesignationCreate(BaseModel):
    label: str = Field(min_length=2, max_length=350)
    reason: str | None = None
    segment_ids: list[UUID] = Field(default_factory=list)
    status: DesignationStatus = DesignationStatus.DRAFT


class DesignationRead(ORMModel):
    id: UUID
    transcript_id: UUID
    matter_id: UUID
    label: str
    reason: str | None
    status: DesignationStatus
    segment_ids_json: list
    created_by_user_id: UUID | None
    created_at: datetime
