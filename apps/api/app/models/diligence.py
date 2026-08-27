"""Due-diligence data room.

A room is a collection of documents uploaded against a matter (the target
company, the counterparty's records, the deal file) with a deterministic
red-flag pass over each document and Q&A over the whole room. The red flags
are rows a lawyer reviews — findings, not verdicts — and the same dedupe
guarantee as the rest of the platform applies: identical content is folded,
never duplicated.
"""
from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import Enum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class DataRoomStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class DataRoom(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "data_rooms"

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(350))
    status: Mapped[DataRoomStatus] = mapped_column(
        Enum(DataRoomStatus, native_enum=False), default=DataRoomStatus.OPEN, index=True
    )
    #: {document_count, flag_count, critical_count, last_check_at}. A cache of
    #: the deterministic red-flag pass, never a separate source of truth.
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    documents = relationship(
        "DataRoomDocument",
        back_populates="room",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="DataRoomDocument.created_at",
    )


class DataRoomDocument(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "data_room_documents"
    __table_args__ = (
        UniqueConstraint("room_id", "sha256", name="uq_data_room_doc_sha"),
    )

    room_id: Mapped[UUID] = mapped_column(
        ForeignKey("data_rooms.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    content_text: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(20), index=True)
    #: [{kind, label, detail, confidence}] from the deterministic pass.
    red_flags_json: Mapped[list] = mapped_column(JSON, default=list)
    findings_count: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    room = relationship("DataRoom", back_populates="documents")
