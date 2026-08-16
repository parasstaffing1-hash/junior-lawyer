"""Medical vertical: records, chronology, causation, and damages.

The medical side of a personal-injury matter is a *ledger problem*: every
claimable rupee must trace to a recorded bill or a statutory formula. These
models hold the firm's medical documents and the derivations on top of them —
chronology, injury↔treatment links, missing-record gaps, and a damages ledger
whose entries carry the source row they were computed from. Nothing here is
prediction; everything is bookkeeping.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

MONEY = Numeric(16, 2)


class MedicalRecordKind(StrEnum):
    DISCHARGE_SUMMARY = "discharge_summary"
    PRESCRIPTION = "prescription"
    BILL = "bill"
    IMAGING = "imaging"
    LAB_REPORT = "lab_report"
    DISABILITY_CERTIFICATE = "disability_certificate"
    OTHER = "other"


class DamagesCategory(StrEnum):
    MEDICAL_COST = "medical_cost"
    FUTURE_MEDICAL = "future_medical"
    LOST_INCOME = "lost_income"
    LOST_EARNING_CAPACITY = "lost_earning_capacity"
    TRANSPORT = "transport"
    ATTENDANT = "attendant"
    PAIN_AND_SUFFERING = "pain_and_suffering"
    OTHER = "other"


class GapSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class MedicalRecord(Base, UUIDMixin, TimestampMixin):
    """One classified medical document (or manually entered record)."""

    __tablename__ = "medical_records"
    __table_args__ = (
        UniqueConstraint("matter_id", "document_id", name="uq_medical_record_matter_document"),
    )

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    record_type: Mapped[MedicalRecordKind] = mapped_column(
        Enum(MedicalRecordKind, native_enum=False), default=MedicalRecordKind.OTHER, index=True
    )
    facility: Mapped[str | None] = mapped_column(String(350), index=True)
    doctor: Mapped[str | None] = mapped_column(String(250))
    service_date: Mapped[date | None] = mapped_column(Date, index=True)
    admitted_on: Mapped[date | None] = mapped_column(Date)
    discharged_on: Mapped[date | None] = mapped_column(Date)
    diagnosis_json: Mapped[list] = mapped_column(JSON, default=list)
    medications_json: Mapped[list] = mapped_column(JSON, default=list)
    procedures_json: Mapped[list] = mapped_column(JSON, default=list)
    total_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    currency: Mapped[str] = mapped_column(String(12), default="INR")
    confidence: Mapped[float] = mapped_column(default=0.5)
    flags_json: Mapped[list] = mapped_column(JSON, default=list)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    chronology: Mapped[list["MedicalChronology"]] = relationship(
        back_populates="record", cascade="all, delete-orphan"
    )


class MedicalInjury(Base, UUIDMixin, TimestampMixin):
    """A recorded injury, kept distinct from any treatment so causation can
    be examined rather than assumed."""

    __tablename__ = "medical_injuries"
    __table_args__ = (UniqueConstraint("matter_id", "code", name="uq_medical_injury_matter_code"),)

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(120), index=True)
    description: Mapped[str] = mapped_column(Text)
    body_part: Mapped[str | None] = mapped_column(String(160))
    severity: Mapped[str] = mapped_column(String(40), default="moderate", index=True)
    pre_existing: Mapped[bool] = mapped_column(Boolean, default=False)
    causation_notes: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    treatment_links: Mapped[list["TreatmentLink"]] = relationship(
        back_populates="injury", cascade="all, delete-orphan"
    )


class TreatmentLink(Base, UUIDMixin, TimestampMixin):
    """Links a treatment record to an injury — the causation chain a court
    will test."""

    __tablename__ = "treatment_links"
    __table_args__ = (
        UniqueConstraint("matter_id", "injury_id", "record_id", name="uq_treatment_link_matter_injury_record"),
    )

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    injury_id: Mapped[UUID] = mapped_column(
        ForeignKey("medical_injuries.id", ondelete="CASCADE"), index=True
    )
    record_id: Mapped[UUID] = mapped_column(
        ForeignKey("medical_records.id", ondelete="CASCADE"), index=True
    )
    basis: Mapped[str] = mapped_column(String(80), default="temporal", index=True)
    notes: Mapped[str | None] = mapped_column(Text)

    injury: Mapped[MedicalInjury] = relationship(back_populates="treatment_links")
    record: Mapped[MedicalRecord] = relationship()


class MedicalChronology(Base, UUIDMixin, TimestampMixin):
    """A date-ordered event derived from a medical record — the timeline a
    demand package and cross-examination both build from."""

    __tablename__ = "medical_chronology"
    __table_args__ = (UniqueConstraint("matter_id", "event_key", name="uq_medical_chronology_matter_event"),)

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    record_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("medical_records.id", ondelete="SET NULL"), nullable=True, index=True
    )
    event_key: Mapped[str] = mapped_column(String(160), index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    category: Mapped[str] = mapped_column(String(80), default="treatment", index=True)
    title: Mapped[str] = mapped_column(String(400))
    description: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    record: Mapped[MedicalRecord | None] = relationship(back_populates="chronology")


class MedicalGap(Base, UUIDMixin, TimestampMixin):
    """A missing-record finding: a treatment interval with no supporting
    document, or a bill sequence jump."""

    __tablename__ = "medical_gaps"

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    from_date: Mapped[date | None] = mapped_column(Date)
    to_date: Mapped[date | None] = mapped_column(Date)
    severity: Mapped[GapSeverity] = mapped_column(
        Enum(GapSeverity, native_enum=False), default=GapSeverity.WARNING, index=True
    )
    title: Mapped[str] = mapped_column(String(400))
    description: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)


class DamagesLedger(Base, UUIDMixin, TimestampMixin):
    """One claimable line item. Every amount traces to a source record or a
    statutory formula noted in `basis`."""

    __tablename__ = "damages_ledger"
    __table_args__ = (UniqueConstraint("matter_id", "category", "source_record_id", name="uq_damages_ledger_matter_cat_source"),)

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    category: Mapped[DamagesCategory] = mapped_column(
        Enum(DamagesCategory, native_enum=False), index=True
    )
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(12), default="INR")
    basis: Mapped[str] = mapped_column(String(120), default="manual")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source_record_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("medical_records.id", ondelete="SET NULL"), nullable=True, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
