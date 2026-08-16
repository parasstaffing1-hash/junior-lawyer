"""Filing packages: what a matter needs before it is ready to file.

A package is the deterministic bridge between a procedure pack and a real
filing. It enumerates the requirements (jurisdiction, limitation, parties,
pleadings, annexures, court fee, affidavit), tracks which artifacts satisfy
each, and produces a readiness percentage with a blocking-item list — the
"can we file today?" answer a junior would give a senior.

Requirements are seeded from a procedure pack's steps; artifacts are the
documents, drafts and calculations that satisfy them.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class FilingPackageStatus(StrEnum):
    DRAFT = "draft"
    IN_PROGRESS = "in_progress"
    READY = "ready"
    FILED = "filed"
    CLOSED = "closed"


class FilingRequirementStatus(StrEnum):
    PENDING = "pending"
    SATISFIED = "satisfied"
    BLOCKING = "blocking"


class FilingRequirementKind(StrEnum):
    """The deterministic checks the readiness engine can actually run."""

    JURISDICTION = "jurisdiction"
    LIMITATION = "limitation"
    PARTIES = "parties"
    PLEADING = "pleading"
    ANNEXURE = "annexure"
    COURT_FEE = "court_fee"
    AFFIDAVIT = "affidavit"
    APPLICATION = "application"
    OTHER = "other"


class FilingArtifactKind(StrEnum):
    LEGAL_DRAFT = "legal_draft"
    EVIDENCE_BUNDLE = "evidence_bundle"
    COURT_FEE = "court_fee"
    AFFIDAVIT = "affidavit"
    DOCUMENT = "document"
    CALCULATION = "calculation"
    OTHER = "other"


class FilingPackage(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "filing_packages"
    __table_args__ = (
        UniqueConstraint("matter_id", "title", name="uq_filing_package_matter_title"),
    )

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    #: The procedure pack this package tracks, if it came from one.
    procedure_pack_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("procedure_packs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(350))
    proceeding_type: Mapped[str] = mapped_column(String(160), index=True)
    status: Mapped[FilingPackageStatus] = mapped_column(
        Enum(FilingPackageStatus, native_enum=False),
        default=FilingPackageStatus.DRAFT,
        index=True,
    )
    #: Readiness 0..1 and the blocking-item list, recomputed by the engine.
    readiness_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    blocking_summary_json: Mapped[list] = mapped_column(JSON, default=list)
    filed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    filed_case_number: Mapped[str | None] = mapped_column(String(160), nullable=True)
    generated_storage_key: Mapped[str | None] = mapped_column(String(900))
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("security_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    requirements = relationship(
        "FilingRequirement",
        back_populates="package",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="FilingRequirement.position",
    )
    artifacts = relationship(
        "FilingArtifact",
        back_populates="package",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class FilingRequirement(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "filing_requirements"
    __table_args__ = (
        UniqueConstraint("package_id", "requirement_key", name="uq_filing_requirement_package_key"),
    )

    package_id: Mapped[UUID] = mapped_column(
        ForeignKey("filing_packages.id", ondelete="CASCADE"), index=True
    )
    requirement_key: Mapped[str] = mapped_column(String(180), index=True)
    kind: Mapped[FilingRequirementKind] = mapped_column(
        Enum(FilingRequirementKind, native_enum=False), index=True
    )
    title: Mapped[str] = mapped_column(String(350))
    description: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, default=0, index=True)
    #: Which procedure step (or checklist item) seeded this requirement.
    procedure_step_code: Mapped[str | None] = mapped_column(String(180), nullable=True, index=True)
    status: Mapped[FilingRequirementStatus] = mapped_column(
        Enum(FilingRequirementStatus, native_enum=False),
        default=FilingRequirementStatus.PENDING,
        index=True,
    )
    #: The engine's explanation of why this is pending or blocking.
    evidence_note: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    package = relationship("FilingPackage", back_populates="requirements")
    artifacts = relationship(
        "FilingArtifact",
        back_populates="requirement",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class FilingArtifact(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "filing_artifacts"
    __table_args__ = (
        UniqueConstraint("requirement_id", "artifact_key", name="uq_filing_artifact_requirement_key"),
    )

    requirement_id: Mapped[UUID] = mapped_column(
        ForeignKey("filing_requirements.id", ondelete="CASCADE"), index=True
    )
    package_id: Mapped[UUID] = mapped_column(
        ForeignKey("filing_packages.id", ondelete="CASCADE"), index=True
    )
    artifact_key: Mapped[str] = mapped_column(String(180), index=True)
    kind: Mapped[FilingArtifactKind] = mapped_column(
        Enum(FilingArtifactKind, native_enum=False), index=True
    )
    title: Mapped[str] = mapped_column(String(350))
    #: The row that satisfies this artifact: a legal draft, an evidence bundle,
    #: a document, or a stored calculation.
    source_type: Mapped[str] = mapped_column(String(80), default="legal_draft")
    source_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)
    source_label: Mapped[str | None] = mapped_column(String(500))
    storage_key: Mapped[str | None] = mapped_column(String(900))
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    package = relationship("FilingPackage", back_populates="artifacts")
    requirement = relationship("FilingRequirement", back_populates="artifacts")
