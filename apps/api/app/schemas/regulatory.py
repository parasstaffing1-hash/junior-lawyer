from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.regulatory import (
    RegulatoryChangeKind,
    RegulatoryChangeSeverity,
    RegulatoryChangeStatus,
    RegulatoryWatchStatus,
)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegulatoryWatchCreate(BaseModel):
    matter_id: UUID | None = None
    source_kind: Literal["statute", "judgment", "notification"] = "statute"
    source_id: UUID | None = None
    label: str = Field(min_length=2, max_length=350)


class RegulatoryWatchRead(ORMModel):
    id: UUID
    organization_id: UUID
    matter_id: UUID | None
    source_kind: str
    source_id: UUID | None
    label: str
    status: RegulatoryWatchStatus
    last_checked_at: datetime | None
    config_json: dict
    created_at: datetime


class RegulatoryWatchUpdate(BaseModel):
    status: RegulatoryWatchStatus


class RegulatoryChangeRecord(BaseModel):
    change_kind: RegulatoryChangeKind = RegulatoryChangeKind.NOTIFICATION
    summary: str = Field(min_length=3, max_length=500)
    detail_text: str | None = None
    severity: RegulatoryChangeSeverity = RegulatoryChangeSeverity.INFO
    detected_on: date | None = None


class RegulatoryChangeRead(ORMModel):
    id: UUID
    watch_id: UUID
    matter_id: UUID | None
    change_kind: RegulatoryChangeKind
    severity: RegulatoryChangeSeverity
    status: RegulatoryChangeStatus
    summary: str
    detail_text: str | None
    source_kind: str | None
    source_id: UUID | None
    source_label: str | None
    dedupe_key: str
    detected_at: datetime
    created_at: datetime


class RegulatoryChangeStatusUpdate(BaseModel):
    status: RegulatoryChangeStatus


class RegulatoryCheckResult(BaseModel):
    checked: int
    new_changes: int
