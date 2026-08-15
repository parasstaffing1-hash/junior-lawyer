from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.ediscovery import (
    CodingDecisionValue,
    DiscoveryBatchStatus,
    DiscoveryDocKind,
    FindingKind,
)


class DiscoveryBatchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    source_description: str | None = None


class DiscoveryBatchRead(BaseModel):
    id: UUID
    matter_id: UUID
    organization_id: UUID
    name: str
    source_description: str | None = None
    status: DiscoveryBatchStatus
    total_items: int
    unique_items: int
    exact_duplicates: int
    near_duplicates: int
    completed_at: datetime | None = None
    stats_json: dict
    metadata_json: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DiscoveryIngestRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1, max_length=2_000_000)
    source_path: str | None = None
    mime_type: str | None = None
    is_email: bool = False
    email_message_id: str | None = None
    email_thread_id: str | None = None
    email_subject: str | None = None
    email_from: str | None = None
    email_to: list[str] | None = None
    email_date: datetime | None = None


class DiscoveryDocumentRead(BaseModel):
    id: UUID
    batch_id: UUID
    matter_id: UUID
    filename: str
    source_path: str | None = None
    file_extension: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    sha256: str
    content_hash: str | None = None
    kind: DiscoveryDocKind
    is_email: bool
    email_message_id: str | None = None
    email_thread_id: str | None = None
    email_subject: str | None = None
    email_from: str | None = None
    email_to_json: list
    email_date: datetime | None = None
    ocr_needed: bool
    language: str | None = None
    pii_flags_json: list
    entity_flags_json: list
    processing_status: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DiscoveryFindingRead(BaseModel):
    id: UUID
    matter_id: UUID
    document_id: UUID
    kind: FindingKind
    label: str
    detail: str | None = None
    confidence: float
    reviewed: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReviewQueueCreate(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    assigned_to: str | None = None
    only_findings: list[str] | None = None


class ReviewQueueRead(BaseModel):
    id: UUID
    matter_id: UUID
    organization_id: UUID
    name: str
    filter_json: dict
    assigned_to: str | None = None
    total_documents: int
    coded_count: int
    relevant_count: int
    privileged_count: int
    status: str
    stats_json: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CodingRequest(BaseModel):
    decision: CodingDecisionValue
    rationale: str | None = None
    coded_by: str | None = None


class CodingDecisionRead(BaseModel):
    id: UUID
    queue_id: UUID
    document_id: UUID
    decision: CodingDecisionValue
    coded_by: str | None = None
    rationale: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ValidationRequest(BaseModel):
    sample_size: int = Field(default=20, ge=5, le=200)
    batch_id: UUID | None = None
