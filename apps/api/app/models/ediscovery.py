"""eDiscovery: ingestion, processing, and review.

A discovery batch is a set of items (emails, attachments, documents) with a
hash for exact dedupe, a normalized hash for near-duplicate clustering, thread
keys for email threading, and a findings table for relevance, privilege and PII
flags. Review happens in queues with per-document coding decisions — each coded
decision is a row a supervisor can audit, and sampling-based validation metrics
are computed from randomly chosen documents, never from the reviewer's queue
order.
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
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin


class DiscoveryBatchStatus(StrEnum):
    INGESTING = "ingesting"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class DiscoveryDocKind(StrEnum):
    EMAIL = "email"
    ATTACHMENT = "attachment"
    DOCUMENT = "document"
    IMAGE = "image"
    ARCHIVE = "archive"
    OTHER = "other"


class DedupeKind(StrEnum):
    EXACT = "exact"
    NEAR = "near"


class CodingDecisionValue(StrEnum):
    RELEVANT = "relevant"
    NOT_RELEVANT = "not_relevant"
    PRIVILEGED = "privileged"
    UNCODED = "uncoded"


class FindingKind(StrEnum):
    RELEVANCE = "relevance"
    PRIVILEGE = "privilege"
    PII = "pii"
    ISSUE = "issue"


class DiscoveryBatch(Base, UUIDMixin, TimestampMixin):
    """One ingestion run — a set of items loaded into the review universe."""

    __tablename__ = "discovery_batches"

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300))
    source_description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[DiscoveryBatchStatus] = mapped_column(
        Enum(DiscoveryBatchStatus, native_enum=False),
        default=DiscoveryBatchStatus.INGESTING,
        index=True,
    )
    total_items: Mapped[int] = mapped_column(Integer, default=0)
    unique_items: Mapped[int] = mapped_column(Integer, default=0)
    exact_duplicates: Mapped[int] = mapped_column(Integer, default=0)
    near_duplicates: Mapped[int] = mapped_column(Integer, default=0)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats_json: Mapped[dict] = mapped_column(JSON, default=dict)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    documents: Mapped[list["DiscoveryDocument"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan"
    )


class DiscoveryDocument(Base, UUIDMixin, TimestampMixin):
    """One item in the review universe, after hashing and processing."""

    __tablename__ = "discovery_documents"
    __table_args__ = (UniqueConstraint("batch_id", "sha256", name="uq_discovery_doc_batch_sha"),)

    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_batches.id", ondelete="CASCADE"), index=True
    )
    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(500))
    source_path: Mapped[str | None] = mapped_column(Text)
    file_extension: Mapped[str | None] = mapped_column(String(20), index=True)
    mime_type: Mapped[str | None] = mapped_column(String(150))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    #: Exact content hash — the dedupe key.
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    #: Normalized content hash — near-duplicate clustering key.
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[DiscoveryDocKind] = mapped_column(
        Enum(DiscoveryDocKind, native_enum=False), default=DiscoveryDocKind.DOCUMENT, index=True
    )
    extracted_text: Mapped[str | None] = mapped_column(Text)
    is_email: Mapped[bool] = mapped_column(Boolean, default=False)
    email_message_id: Mapped[str | None] = mapped_column(String(300), index=True)
    email_thread_id: Mapped[str | None] = mapped_column(String(300), index=True)
    email_subject: Mapped[str | None] = mapped_column(String(500))
    email_from: Mapped[str | None] = mapped_column(String(300))
    email_to_json: Mapped[list] = mapped_column(JSON, default=list)
    email_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    ocr_needed: Mapped[bool] = mapped_column(Boolean, default=False)
    ocr_used: Mapped[bool] = mapped_column(Boolean, default=False)
    language: Mapped[str | None] = mapped_column(String(20), index=True)
    pii_flags_json: Mapped[list] = mapped_column(JSON, default=list)
    entity_flags_json: Mapped[list] = mapped_column(JSON, default=list)
    processing_status: Mapped[str] = mapped_column(String(30), default="processed", index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    batch: Mapped[DiscoveryBatch] = relationship(back_populates="documents")
    clusters: Mapped[list["DiscoveryDedupeCluster"]] = relationship(
        secondary="discovery_cluster_documents", back_populates="documents"
    )
    findings: Mapped[list["DiscoveryFinding"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DiscoveryDedupeCluster(Base, UUIDMixin, TimestampMixin):
    """A group of documents that are the same item (exact) or near copies
    (same content modulo whitespace/formatting)."""

    __tablename__ = "discovery_dedupe_clusters"

    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_batches.id", ondelete="CASCADE"), index=True
    )
    cluster_key: Mapped[str] = mapped_column(String(64), index=True)
    dedupe_kind: Mapped[DedupeKind] = mapped_column(
        Enum(DedupeKind, native_enum=False), default=DedupeKind.EXACT, index=True
    )
    member_count: Mapped[int] = mapped_column(Integer, default=1)
    representative_id: Mapped[UUID | None] = mapped_column(nullable=True, index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    documents: Mapped[list[DiscoveryDocument]] = relationship(
        secondary="discovery_cluster_documents", back_populates="clusters"
    )


class DiscoveryClusterDocument(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "discovery_cluster_documents"

    cluster_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_dedupe_clusters.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_documents.id", ondelete="CASCADE"), index=True
    )


class DiscoveryReviewQueue(Base, UUIDMixin, TimestampMixin):
    """A review batch assigned to reviewers, with coding progress."""

    __tablename__ = "discovery_review_queues"

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300))
    filter_json: Mapped[dict] = mapped_column(JSON, default=dict)
    assigned_to: Mapped[str | None] = mapped_column(String(300), index=True)
    total_documents: Mapped[int] = mapped_column(Integer, default=0)
    coded_count: Mapped[int] = mapped_column(Integer, default=0)
    relevant_count: Mapped[int] = mapped_column(Integer, default=0)
    privileged_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)
    stats_json: Mapped[dict] = mapped_column(JSON, default=dict)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    decisions: Mapped[list["DiscoveryCodingDecision"]] = relationship(
        back_populates="queue", cascade="all, delete-orphan"
    )


class DiscoveryCodingDecision(Base, UUIDMixin, TimestampMixin):
    """One reviewer's coding decision — auditable and attributable."""

    __tablename__ = "discovery_coding_decisions"
    __table_args__ = (
        UniqueConstraint("queue_id", "document_id", name="uq_discovery_coding_queue_doc"),
    )

    queue_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_review_queues.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_documents.id", ondelete="CASCADE"), index=True
    )
    decision: Mapped[CodingDecisionValue] = mapped_column(
        Enum(CodingDecisionValue, native_enum=False), index=True
    )
    coded_by: Mapped[str | None] = mapped_column(String(300), index=True)
    rationale: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    queue: Mapped[DiscoveryReviewQueue] = relationship(back_populates="decisions")
    document: Mapped[DiscoveryDocument] = relationship()


class DiscoveryFinding(Base, UUIDMixin, TimestampMixin):
    """A machine finding: relevance signal, privilege indicator, PII hit, or
    issue code. Every finding is a row, so a reviewer can trace why a document
    was surfaced and overrule it."""

    __tablename__ = "discovery_findings"
    __table_args__ = (
        UniqueConstraint("matter_id", "document_id", "kind", "label", name="uq_discovery_finding_doc_kind_label"),
    )

    matter_id: Mapped[UUID] = mapped_column(
        ForeignKey("matters.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("discovery_documents.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[FindingKind] = mapped_column(
        Enum(FindingKind, native_enum=False), index=True
    )
    label: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(default=0.5)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    document: Mapped[DiscoveryDocument] = relationship(back_populates="findings")
