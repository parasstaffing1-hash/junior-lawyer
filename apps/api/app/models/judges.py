"""Judge and court intelligence.

A judge profile aggregates what the firm's own records already show about a
bench: the matters it has appeared before, the subjects those matters turned
on, the authorities most frequently cited to that bench, disposal patterns,
and typical hearing gaps. Everything is presented as *verifiable history* with
source links — the aggregations are counts over recorded rows, never outcome
predictions.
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


class JudgeProfileStatus(StrEnum):
    BUILDING = "building"
    VERIFIED = "verified"
    STALE = "stale"


class JudgeProfile(Base, UUIDMixin, TimestampMixin):
    """One row per judge as seen by the firm's records."""

    __tablename__ = "judge_profiles"
    __table_args__ = (
        UniqueConstraint("organization_id", "normalized_name", "court_name", name="uq_judge_profile_org_name_court"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300), index=True)
    normalized_name: Mapped[str] = mapped_column(String(300), index=True)
    court_name: Mapped[str] = mapped_column(String(350), index=True)
    court_level: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    status: Mapped[JudgeProfileStatus] = mapped_column(
        Enum(JudgeProfileStatus, native_enum=False), default=JudgeProfileStatus.BUILDING, index=True
    )
    #: Verified judges have at least one matter where the name matches a record
    #: the firm marked reviewed — the profile says so rather than guessing.
    verified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    #: Counts over recorded rows, refreshed on demand.
    matters_appeared: Mapped[int] = mapped_column(Integer, default=0)
    matters_ongoing: Mapped[int] = mapped_column(Integer, default=0)
    matters_closed: Mapped[int] = mapped_column(Integer, default=0)
    disposals: Mapped[int] = mapped_column(Integer, default=0)
    adjournment_count: Mapped[int] = mapped_column(Integer, default=0)
    #: Aggregate statistics, recomputed by the intelligence service.
    stats_json: Mapped[dict] = mapped_column(JSON, default=dict)
    #: Source rows this profile was built from: matter ids, hearing ids.
    sources_json: Mapped[list] = mapped_column(JSON, default=list)
    last_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    citations: Mapped[list["JudgeCitationAggregate"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )


class JudgeCitationAggregate(Base, UUIDMixin, TimestampMixin):
    """An authority (statute section or judgment) cited before a bench, with
    the matters where it was cited — the frequently-cited-authorities view."""

    __tablename__ = "judge_citation_aggregates"
    __table_args__ = (
        UniqueConstraint("judge_profile_id", "citation_key", name="uq_judge_citation_aggregate"),
    )

    judge_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("judge_profiles.id", ondelete="CASCADE"), index=True
    )
    citation_key: Mapped[str] = mapped_column(String(220), index=True)
    citation_label: Mapped[str] = mapped_column(String(500))
    authority_type: Mapped[str] = mapped_column(String(40), default="other", index=True)
    statute_section_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)
    judgment_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)
    times_cited: Mapped[int] = mapped_column(Integer, default=0)
    matters_json: Mapped[list] = mapped_column(JSON, default=list)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    profile = relationship("JudgeProfile", back_populates="citations")
