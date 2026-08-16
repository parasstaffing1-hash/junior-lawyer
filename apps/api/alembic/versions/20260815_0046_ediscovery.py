"""eDiscovery tables.

Revision ID: 20260815_0046
Revises: 20260815_0045
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0046"
down_revision: Union[str, None] = "20260815_0045"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "discovery_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("source_description", sa.Text(), nullable=True),
        sa.Column("status", sa.Enum("INGESTING", "PROCESSING", "READY", "FAILED", name="discoverybatchstatus", native_enum=False), nullable=False),
        sa.Column("total_items", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("unique_items", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("exact_duplicates", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("near_duplicates", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stats_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_discovery_batches_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_discovery_batches_organization_id_organizations"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_batches")),
    )
    op.create_index(op.f("ix_discovery_batches_matter_id"), "discovery_batches", ["matter_id"])
    op.create_index(op.f("ix_discovery_batches_organization_id"), "discovery_batches", ["organization_id"])
    op.create_index(op.f("ix_discovery_batches_status"), "discovery_batches", ["status"])

    op.create_table(
        "discovery_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=True),
        sa.Column("file_extension", sa.String(length=20), nullable=True),
        sa.Column("mime_type", sa.String(length=150), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("kind", sa.Enum("EMAIL", "ATTACHMENT", "DOCUMENT", "IMAGE", "ARCHIVE", "OTHER", name="discoverydockind", native_enum=False), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("is_email", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("email_message_id", sa.String(length=300), nullable=True),
        sa.Column("email_thread_id", sa.String(length=300), nullable=True),
        sa.Column("email_subject", sa.String(length=500), nullable=True),
        sa.Column("email_from", sa.String(length=300), nullable=True),
        sa.Column("email_to_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("email_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ocr_needed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("ocr_used", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("language", sa.String(length=20), nullable=True),
        sa.Column("pii_flags_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("entity_flags_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("processing_status", sa.String(length=30), nullable=False, server_default=sa.text("'processed'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["discovery_batches.id"], name=op.f("fk_discovery_documents_batch_id_discovery_batches"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_discovery_documents_matter_id_matters"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_documents")),
        sa.UniqueConstraint("batch_id", "sha256", name=op.f("uq_discovery_doc_batch_sha")),
    )
    op.create_index(op.f("ix_discovery_documents_batch_id"), "discovery_documents", ["batch_id"])
    op.create_index(op.f("ix_discovery_documents_matter_id"), "discovery_documents", ["matter_id"])
    op.create_index(op.f("ix_discovery_documents_file_extension"), "discovery_documents", ["file_extension"])
    op.create_index(op.f("ix_discovery_documents_sha256"), "discovery_documents", ["sha256"])
    op.create_index(op.f("ix_discovery_documents_content_hash"), "discovery_documents", ["content_hash"])
    op.create_index(op.f("ix_discovery_documents_kind"), "discovery_documents", ["kind"])
    op.create_index(op.f("ix_discovery_documents_email_message_id"), "discovery_documents", ["email_message_id"])
    op.create_index(op.f("ix_discovery_documents_email_thread_id"), "discovery_documents", ["email_thread_id"])
    op.create_index(op.f("ix_discovery_documents_email_date"), "discovery_documents", ["email_date"])
    op.create_index(op.f("ix_discovery_documents_language"), "discovery_documents", ["language"])
    op.create_index(op.f("ix_discovery_documents_processing_status"), "discovery_documents", ["processing_status"])

    op.create_table(
        "discovery_dedupe_clusters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("cluster_key", sa.String(length=64), nullable=False),
        sa.Column("dedupe_kind", sa.Enum("EXACT", "NEAR", name="dedupekind", native_enum=False), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("representative_id", sa.Uuid(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["discovery_batches.id"], name=op.f("fk_discovery_dedupe_clusters_batch_id_discovery_batches"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_dedupe_clusters")),
    )
    op.create_index(op.f("ix_discovery_dedupe_clusters_batch_id"), "discovery_dedupe_clusters", ["batch_id"])
    op.create_index(op.f("ix_discovery_dedupe_clusters_cluster_key"), "discovery_dedupe_clusters", ["cluster_key"])
    op.create_index(op.f("ix_discovery_dedupe_clusters_dedupe_kind"), "discovery_dedupe_clusters", ["dedupe_kind"])
    op.create_index(op.f("ix_discovery_dedupe_clusters_representative_id"), "discovery_dedupe_clusters", ["representative_id"])

    op.create_table(
        "discovery_cluster_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["cluster_id"], ["discovery_dedupe_clusters.id"], name=op.f("fk_discovery_cluster_documents_cluster_id_discovery_dedupe_clusters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["discovery_documents.id"], name=op.f("fk_discovery_cluster_documents_document_id_discovery_documents"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_cluster_documents")),
    )
    op.create_index(op.f("ix_discovery_cluster_documents_cluster_id"), "discovery_cluster_documents", ["cluster_id"])
    op.create_index(op.f("ix_discovery_cluster_documents_document_id"), "discovery_cluster_documents", ["document_id"])

    op.create_table(
        "discovery_review_queues",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("filter_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("assigned_to", sa.String(length=300), nullable=True),
        sa.Column("total_documents", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("coded_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("relevant_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("privileged_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(length=30), nullable=False, server_default=sa.text("'open'")),
        sa.Column("stats_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_discovery_review_queues_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_discovery_review_queues_organization_id_organizations"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_review_queues")),
    )
    op.create_index(op.f("ix_discovery_review_queues_matter_id"), "discovery_review_queues", ["matter_id"])
    op.create_index(op.f("ix_discovery_review_queues_organization_id"), "discovery_review_queues", ["organization_id"])
    op.create_index(op.f("ix_discovery_review_queues_assigned_to"), "discovery_review_queues", ["assigned_to"])
    op.create_index(op.f("ix_discovery_review_queues_status"), "discovery_review_queues", ["status"])

    op.create_table(
        "discovery_coding_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("queue_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.Enum("RELEVANT", "NOT_RELEVANT", "PRIVILEGED", "UNCODED", name="codingdecisionvalue", native_enum=False), nullable=False),
        sa.Column("coded_by", sa.String(length=300), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["discovery_documents.id"], name=op.f("fk_discovery_coding_decisions_document_id_discovery_documents"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["queue_id"], ["discovery_review_queues.id"], name=op.f("fk_discovery_coding_decisions_queue_id_discovery_review_queues"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_coding_decisions")),
        sa.UniqueConstraint("queue_id", "document_id", name=op.f("uq_discovery_coding_queue_doc")),
    )
    op.create_index(op.f("ix_discovery_coding_decisions_queue_id"), "discovery_coding_decisions", ["queue_id"])
    op.create_index(op.f("ix_discovery_coding_decisions_document_id"), "discovery_coding_decisions", ["document_id"])
    op.create_index(op.f("ix_discovery_coding_decisions_decision"), "discovery_coding_decisions", ["decision"])
    op.create_index(op.f("ix_discovery_coding_decisions_coded_by"), "discovery_coding_decisions", ["coded_by"])

    op.create_table(
        "discovery_findings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Enum("RELEVANCE", "PRIVILEGE", "PII", "ISSUE", name="findingkind", native_enum=False), nullable=False),
        sa.Column("label", sa.String(length=300), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default=sa.text("0.5")),
        sa.Column("reviewed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["discovery_documents.id"], name=op.f("fk_discovery_findings_document_id_discovery_documents"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_discovery_findings_matter_id_matters"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_findings")),
        sa.UniqueConstraint("matter_id", "document_id", "kind", "label", name=op.f("uq_discovery_finding_doc_kind_label")),
    )
    op.create_index(op.f("ix_discovery_findings_matter_id"), "discovery_findings", ["matter_id"])
    op.create_index(op.f("ix_discovery_findings_document_id"), "discovery_findings", ["document_id"])
    op.create_index(op.f("ix_discovery_findings_kind"), "discovery_findings", ["kind"])
    op.create_index(op.f("ix_discovery_findings_reviewed"), "discovery_findings", ["reviewed"])


def downgrade() -> None:
    op.drop_index(op.f("ix_discovery_findings_reviewed"), table_name="discovery_findings")
    op.drop_index(op.f("ix_discovery_findings_kind"), table_name="discovery_findings")
    op.drop_index(op.f("ix_discovery_findings_document_id"), table_name="discovery_findings")
    op.drop_index(op.f("ix_discovery_findings_matter_id"), table_name="discovery_findings")
    op.drop_table("discovery_findings")
    op.drop_index(op.f("ix_discovery_coding_decisions_decision"), table_name="discovery_coding_decisions")
    op.drop_index(op.f("ix_discovery_coding_decisions_coded_by"), table_name="discovery_coding_decisions")
    op.drop_index(op.f("ix_discovery_coding_decisions_document_id"), table_name="discovery_coding_decisions")
    op.drop_index(op.f("ix_discovery_coding_decisions_queue_id"), table_name="discovery_coding_decisions")
    op.drop_table("discovery_coding_decisions")
    op.drop_index(op.f("ix_discovery_review_queues_status"), table_name="discovery_review_queues")
    op.drop_index(op.f("ix_discovery_review_queues_assigned_to"), table_name="discovery_review_queues")
    op.drop_index(op.f("ix_discovery_review_queues_organization_id"), table_name="discovery_review_queues")
    op.drop_index(op.f("ix_discovery_review_queues_matter_id"), table_name="discovery_review_queues")
    op.drop_table("discovery_review_queues")
    op.drop_index(op.f("ix_discovery_cluster_documents_document_id"), table_name="discovery_cluster_documents")
    op.drop_index(op.f("ix_discovery_cluster_documents_cluster_id"), table_name="discovery_cluster_documents")
    op.drop_table("discovery_cluster_documents")
    op.drop_index(op.f("ix_discovery_dedupe_clusters_representative_id"), table_name="discovery_dedupe_clusters")
    op.drop_index(op.f("ix_discovery_dedupe_clusters_dedupe_kind"), table_name="discovery_dedupe_clusters")
    op.drop_index(op.f("ix_discovery_dedupe_clusters_cluster_key"), table_name="discovery_dedupe_clusters")
    op.drop_index(op.f("ix_discovery_dedupe_clusters_batch_id"), table_name="discovery_dedupe_clusters")
    op.drop_table("discovery_dedupe_clusters")
    op.drop_index(op.f("ix_discovery_documents_processing_status"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_language"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_email_date"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_email_thread_id"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_email_message_id"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_kind"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_content_hash"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_sha256"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_file_extension"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_matter_id"), table_name="discovery_documents")
    op.drop_index(op.f("ix_discovery_documents_batch_id"), table_name="discovery_documents")
    op.drop_table("discovery_documents")
    op.drop_index(op.f("ix_discovery_batches_status"), table_name="discovery_batches")
    op.drop_index(op.f("ix_discovery_batches_organization_id"), table_name="discovery_batches")
    op.drop_index(op.f("ix_discovery_batches_matter_id"), table_name="discovery_batches")
    op.drop_table("discovery_batches")
