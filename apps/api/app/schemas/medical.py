from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.medical import DamagesCategory, GapSeverity, MedicalRecordKind


class MedicalRecordCreate(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    document_id: UUID | None = None
    record_type: MedicalRecordKind | None = None


class MedicalRecordRead(BaseModel):
    id: UUID
    matter_id: UUID
    document_id: UUID | None = None
    record_type: MedicalRecordKind
    facility: str | None = None
    doctor: str | None = None
    service_date: date | None = None
    admitted_on: date | None = None
    discharged_on: date | None = None
    diagnosis_json: list
    medications_json: list
    procedures_json: list
    total_cost: Decimal | None = None
    currency: str
    confidence: float
    flags_json: list
    metadata_json: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MedicalChronologyRead(BaseModel):
    id: UUID
    matter_id: UUID
    record_id: UUID | None = None
    event_key: str
    event_date: date | None = None
    category: str
    title: str
    description: str | None = None
    metadata_json: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MedicalGapRead(BaseModel):
    id: UUID
    matter_id: UUID
    from_date: date | None = None
    to_date: date | None = None
    severity: GapSeverity
    title: str
    description: str | None = None
    metadata_json: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DamagesLedgerRead(BaseModel):
    id: UUID
    matter_id: UUID
    category: DamagesCategory
    amount: Decimal
    currency: str
    basis: str
    verified: bool
    source_record_id: UUID | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DamagesRequest(BaseModel):
    victim_age: int = Field(ge=0, le=120)
    monthly_income: Decimal = Field(ge=0)
    disability_percent: int = Field(default=0, ge=0, le=100)
    fatal: bool = False
    pain_and_suffering: Decimal = Field(default=0, ge=0)
    transport: Decimal = Field(default=0, ge=0)
    attendant: Decimal = Field(default=0, ge=0)
    funeral: Decimal = Field(default=0, ge=0)


class DemandPackageRequest(DamagesRequest):
    pass


class DamagesItemRead(BaseModel):
    category: str
    amount: str
    basis: str


class DamagesRead(BaseModel):
    matter_id: str
    age: int
    monthly_income: str
    disability_percent: int
    fatal: bool
    multiplier: int
    items: list[DamagesItemRead]
    grand_total: str
    disclaimer: str


class DemandPackageRead(BaseModel):
    matter_id: str
    prepared_on: str
    chronology: list[dict]
    gaps: list[dict]
    damages: DamagesRead
