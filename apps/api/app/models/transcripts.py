"""Transcript intelligence: depositions and hearings on the file.

A transcript is the text plus its timed segments — the output of the platform's
ASR worker or a typist, once it exists. The legal layer lives on top:
summaries, the issues the transcript touches, and designations tied to exact
segments, so a passage can be quoted in submissions with its timestamp.

Everything here is a row a lawyer owns. A designation is a proposal of what to
cite, never an automatic filing.
"""
from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import Enum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class TranscriptStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"


class DesignationStatus(StrEnum):
    DRAFT = "draft"
    FINAL = "final"


class Transcript(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "transcripts"

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(350))
    language: Mapped[str] = mapped_column(String(20), default="en", index=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    source_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[TranscriptStatus] = mapped_column(
        Enum(TranscriptStatus, native_enum=False), default=TranscriptStatus.PENDING, index=True
    )
    transcript_text: Mapped[str] = mapped_column(Text)
    speaker_count: Mapped[int] = mapped_column(Integer, default=0)
    #: {mode, summary, issues, ai_run_id, verification_status, note}. Written
    #: by summarize(); the row is a cache of the latest run, never a source of
    #: truth separate from the AI run it points at.
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    segments = relationship(
        "TranscriptSegment",
        back_populates="transcript",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="TranscriptSegment.ordinal",
    )
    designations = relationship(
        "TranscriptDesignation",
        back_populates="transcript",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="TranscriptDesignation.created_at",
    )


class TranscriptSegment(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "transcript_segments"
    __table_args__ = (
        UniqueConstraint("transcript_id", "ordinal", name="uq_transcript_segment_ordinal"),
    )

    transcript_id: Mapped[UUID] = mapped_column(
        ForeignKey("transcripts.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, index=True)
    start_ms: Mapped[int | None] = mapped_column(Integer)
    end_ms: Mapped[int | None] = mapped_column(Integer)
    speaker: Mapped[str | None] = mapped_column(String(200), index=True)
    text: Mapped[str] = mapped_column(Text)

    transcript = relationship("Transcript", back_populates="segments")


class TranscriptDesignation(Base, UUIDMixin, TimestampMixin):
    """A passage the file may want to rely on, tied to exact segments."""

    __tablename__ = "transcript_designations"

    transcript_id: Mapped[UUID] = mapped_column(
        ForeignKey("transcripts.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(350))
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[DesignationStatus] = mapped_column(
        Enum(DesignationStatus, native_enum=False), default=DesignationStatus.DRAFT, index=True
    )
    segment_ids_json: Mapped[list] = mapped_column(JSON, default=list)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("security_users.id", ondelete="SET NULL"), nullable=True
    )

    transcript = relationship("Transcript", back_populates="designations")
