"""Regulatory change alerts: what changed in the law the firm relies on.

A firm (or a matter) watches a statute section or a legal source. When an
amendment, notification or judgment touches it, a change row materialises with
the dedupe guarantee that the same upstream event is never alerted twice. The
change is a row a lawyer reviews — the alert points at the source, it never
claims to be the law.

The diff sources are the existing legal-data tables: `StatuteAmendmentEvent`
records amendments against `statute_sections`, and a watch on a section picks
those up on check. Judgment and notification watches are populated by recorded
changes, because no open feed exists for them — the same data-access boundary
the roadmap already owns.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class RegulatoryWatchStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    CLOSED = "closed"


class RegulatoryChangeKind(StrEnum):
    AMENDMENT = "amendment"
    NOTIFICATION = "notification"
    NEW_JUDGMENT = "new_judgment"
    REPEAL = "repeal"


class RegulatoryChangeSeverity(StrEnum):
    INFO = "info"
    MEDIUM = "medium"
    HIGH = "high"


class RegulatoryChangeStatus(StrEnum):
    NEW = "new"
    SEEN = "seen"
    DISMISSED = "dismissed"


class RegulatoryWatch(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "regulatory_watches"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "source_kind", "source_id", name="uq_regulatory_watch_org_source"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    #: Null for a firm-wide watch that applies to every matter touching the source.
    matter_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("matters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: "statute" (a statute_sections row), "judgment" (a judgments row), or
    #: "notification" (manual changes only).
    source_kind: Mapped[str] = mapped_column(String(30), index=True)
    source_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)
    label: Mapped[str] = mapped_column(String(350))
    status: Mapped[RegulatoryWatchStatus] = mapped_column(
        Enum(RegulatoryWatchStatus, native_enum=False),
        default=RegulatoryWatchStatus.ACTIVE,
        index=True,
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)

    changes = relationship(
        "RegulatoryChange",
        back_populates="watch",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="RegulatoryChange.detected_at.desc()",
    )


class RegulatoryChange(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "regulatory_changes"
    __table_args__ = (
        UniqueConstraint("watch_id", "dedupe_key", name="uq_regulatory_change_watch_dedupe"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    watch_id: Mapped[UUID] = mapped_column(
        ForeignKey("regulatory_watches.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("matters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    change_kind: Mapped[RegulatoryChangeKind] = mapped_column(
        Enum(RegulatoryChangeKind, native_enum=False), index=True
    )
    severity: Mapped[RegulatoryChangeSeverity] = mapped_column(
        Enum(RegulatoryChangeSeverity, native_enum=False),
        default=RegulatoryChangeSeverity.INFO,
        index=True,
    )
    status: Mapped[RegulatoryChangeStatus] = mapped_column(
        Enum(RegulatoryChangeStatus, native_enum=False),
        default=RegulatoryChangeStatus.NEW,
        index=True,
    )
    summary: Mapped[str] = mapped_column(String(500))
    detail_text: Mapped[str | None] = mapped_column(Text)
    source_kind: Mapped[str | None] = mapped_column(String(30), index=True)
    source_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)
    source_label: Mapped[str | None] = mapped_column(String(350))
    #: Stable per upstream event, so a re-check never duplicates an alert.
    dedupe_key: Mapped[str] = mapped_column(String(200), index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    watch = relationship("RegulatoryWatch", back_populates="changes")
