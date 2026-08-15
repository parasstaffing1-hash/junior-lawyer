from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.filing import (
    FilingArtifactKind,
    FilingPackageStatus,
    FilingRequirementKind,
    FilingRequirementStatus,
)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class FilingPackageCreate(BaseModel):
    title: str = Field(min_length=2, max_length=350)
    proceeding_type: str = Field(min_length=2, max_length=160)
    procedure_pack_id: UUID | None = None
    required_pleadings: list[str] = Field(default_factory=list)
    notes: str | None = None


class FilingPackageRead(ORMModel):
    id: UUID
    matter_id: UUID
    procedure_pack_id: UUID | None
    title: str
    proceeding_type: str
    status: FilingPackageStatus
    readiness_score: float
    blocking_summary_json: list = Field(default_factory=list)
    filed_on: date | None
    filed_case_number: str | None
    generated_storage_key: str | None
    sha256: str | None
    notes: str | None
    metadata_json: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class FilingPackageDetail(FilingPackageRead):
    requirements: list["FilingRequirementRead"] = Field(default_factory=list)
    artifacts: list["FilingArtifactRead"] = Field(default_factory=list)


class FilingRequirementRead(ORMModel):
    id: UUID
    package_id: UUID
    requirement_key: str
    kind: FilingRequirementKind
    title: str
    description: str | None
    position: int
    procedure_step_code: str | None
    status: FilingRequirementStatus
    evidence_note: str | None
    metadata_json: dict = Field(default_factory=dict)


class FilingArtifactCreate(BaseModel):
    requirement_id: UUID
    artifact_key: str = Field(min_length=1, max_length=180)
    kind: FilingArtifactKind = FilingArtifactKind.OTHER
    title: str = Field(min_length=2, max_length=350)
    source_type: str = "legal_draft"
    source_id: UUID | None = None
    source_label: str | None = None
    verified: bool = False


class FilingArtifactRead(ORMModel):
    id: UUID
    requirement_id: UUID
    package_id: UUID
    artifact_key: str
    kind: FilingArtifactKind
    title: str
    source_type: str
    source_id: UUID | None
    source_label: str | None
    storage_key: str | None
    sha256: str | None
    verified: bool
    metadata_json: dict = Field(default_factory=dict)


class FilingPackageUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=350)
    status: FilingPackageStatus | None = None
    filed_on: date | None = None
    filed_case_number: str | None = Field(default=None, max_length=160)
    notes: str | None = None
