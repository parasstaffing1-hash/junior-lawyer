"""Transcript intelligence tables.

Revision ID: 20260815_0047
Revises: 20260815_0046
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0047"
down_revision: Union[str, None] = "20260815_0046"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "transcripts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=350), nullable=False),
        sa.Column("language", sa.String(length=20), nullable=False, server_default=sa.text("'en'")),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("source_document_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Enum("PENDING", "PROCESSED", "FAILED", name="transcriptstatus", native_enum=False), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("transcript_text", sa.Text(), nullable=False),
        sa.Column("speaker_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("summary_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_transcripts_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_transcripts_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_document_id"], ["documents.id"], name=op.f("fk_transcripts_source_document_id_documents"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcripts")),
    )
    op.create_index(op.f("ix_transcripts_organization_id"), "transcripts", ["organization_id"])
    op.create_index(op.f("ix_transcripts_matter_id"), "transcripts", ["matter_id"])
    op.create_index(op.f("ix_transcripts_language"), "transcripts", ["language"])
    op.create_index(op.f("ix_transcripts_source_document_id"), "transcripts", ["source_document_id"])
    op.create_index(op.f("ix_transcripts_status"), "transcripts", ["status"])

    op.create_table(
        "transcript_segments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transcript_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=True),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.Column("speaker", sa.String(length=200), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["transcript_id"], ["transcripts.id"], name=op.f("fk_transcript_segments_transcript_id_transcripts"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcript_segments")),
        sa.UniqueConstraint("transcript_id", "ordinal", name=op.f("uq_transcript_segment_ordinal")),
    )
    op.create_index(op.f("ix_transcript_segments_transcript_id"), "transcript_segments", ["transcript_id"])
    op.create_index(op.f("ix_transcript_segments_ordinal"), "transcript_segments", ["ordinal"])
    op.create_index(op.f("ix_transcript_segments_speaker"), "transcript_segments", ["speaker"])

    op.create_table(
        "transcript_designations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transcript_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(length=350), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("status", sa.Enum("DRAFT", "FINAL", name="designationstatus", native_enum=False), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("segment_ids_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_transcript_designations_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["security_users.id"], name=op.f("fk_transcript_designations_created_by_user_id_security_users"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["transcript_id"], ["transcripts.id"], name=op.f("fk_transcript_designations_transcript_id_transcripts"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transcript_designations")),
    )
    op.create_index(op.f("ix_transcript_designations_transcript_id"), "transcript_designations", ["transcript_id"])
    op.create_index(op.f("ix_transcript_designations_matter_id"), "transcript_designations", ["matter_id"])
    op.create_index(op.f("ix_transcript_designations_status"), "transcript_designations", ["status"])


def downgrade() -> None:
    op.drop_index(op.f("ix_transcript_designations_status"), table_name="transcript_designations")
    op.drop_index(op.f("ix_transcript_designations_matter_id"), table_name="transcript_designations")
    op.drop_index(op.f("ix_transcript_designations_transcript_id"), table_name="transcript_designations")
    op.drop_table("transcript_designations")
    op.drop_index(op.f("ix_transcript_segments_speaker"), table_name="transcript_segments")
    op.drop_index(op.f("ix_transcript_segments_ordinal"), table_name="transcript_segments")
    op.drop_index(op.f("ix_transcript_segments_transcript_id"), table_name="transcript_segments")
    op.drop_table("transcript_segments")
    op.drop_index(op.f("ix_transcripts_status"), table_name="transcripts")
    op.drop_index(op.f("ix_transcripts_source_document_id"), table_name="transcripts")
    op.drop_index(op.f("ix_transcripts_language"), table_name="transcripts")
    op.drop_index(op.f("ix_transcripts_matter_id"), table_name="transcripts")
    op.drop_index(op.f("ix_transcripts_organization_id"), table_name="transcripts")
    op.drop_table("transcripts")
