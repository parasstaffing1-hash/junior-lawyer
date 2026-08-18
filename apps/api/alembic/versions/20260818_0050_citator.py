"""citator: judgment treatments and rolled-up authority status

Two tables. `judgment_treatments` is one later court's treatment of one earlier
judgment, anchored to the citation occurrence it was read from so the evidence
is always recoverable. `judgment_authority_status` is the rolled-up standing,
a cache rebuilt from those rows so a citation check is one indexed read.

Revision ID: 20260818_0050
Revises: 20260815_0049
Create Date: 2026-08-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260818_0050"
down_revision: Union[str, None] = "20260815_0049"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "judgment_treatments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "citation_id",
            sa.Uuid(),
            sa.ForeignKey("judgment_citations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "citing_judgment_id",
            sa.Uuid(),
            sa.ForeignKey("judgments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "cited_judgment_id",
            sa.Uuid(),
            sa.ForeignKey("judgments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "treatment",
            sa.Enum(
                "FOLLOWED", "APPROVED", "RELIED_ON", "CITED", "EXPLAINED",
                "DISTINGUISHED", "DOUBTED", "NOT_FOLLOWED", "OVERRULED",
                name="treatmentkind", native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.Enum("EXTRACTED", "MANUAL", name="treatmentsource", native_enum=False),
            nullable=False,
        ),
        sa.Column(
            "paragraph_id",
            sa.Uuid(),
            sa.ForeignKey("judgment_paragraphs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("paragraph_number", sa.String(length=60), nullable=True),
        sa.Column("evidence_quote", sa.Text(), nullable=False, server_default=""),
        sa.Column("rule_code", sa.String(length=80), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("verified_by", sa.String(length=200), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("citation_id", name="uq_judgment_treatment_citation"),
    )
    op.create_index("ix_judgment_treatments_citation_id", "judgment_treatments", ["citation_id"])
    op.create_index(
        "ix_judgment_treatments_citing_judgment_id", "judgment_treatments", ["citing_judgment_id"]
    )
    op.create_index(
        "ix_judgment_treatments_cited_judgment_id", "judgment_treatments", ["cited_judgment_id"]
    )
    op.create_index("ix_judgment_treatments_treatment", "judgment_treatments", ["treatment"])
    op.create_index("ix_judgment_treatments_source", "judgment_treatments", ["source"])
    op.create_index("ix_judgment_treatments_paragraph_id", "judgment_treatments", ["paragraph_id"])
    op.create_index("ix_judgment_treatments_rule_code", "judgment_treatments", ["rule_code"])
    op.create_index("ix_judgment_treatments_verified", "judgment_treatments", ["verified"])
    op.create_index("ix_judgment_treatments_rejected", "judgment_treatments", ["rejected"])

    op.create_table(
        "judgment_authority_status",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "judgment_id",
            sa.Uuid(),
            sa.ForeignKey("judgments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "health",
            sa.Enum(
                "GOOD", "CAUTION", "NEGATIVE", "OVERRULED", "UNKNOWN",
                name="authorityhealth", native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("treatment_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("positive_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("negative_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("overruled_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("verified_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_treatment_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("judgment_id", name="uq_judgment_authority_status_judgment"),
    )
    op.create_index(
        "ix_judgment_authority_status_judgment_id", "judgment_authority_status", ["judgment_id"]
    )
    op.create_index("ix_judgment_authority_status_health", "judgment_authority_status", ["health"])


def downgrade() -> None:
    op.drop_index("ix_judgment_authority_status_health", table_name="judgment_authority_status")
    op.drop_index(
        "ix_judgment_authority_status_judgment_id", table_name="judgment_authority_status"
    )
    op.drop_table("judgment_authority_status")

    for index in (
        "ix_judgment_treatments_rejected",
        "ix_judgment_treatments_verified",
        "ix_judgment_treatments_rule_code",
        "ix_judgment_treatments_paragraph_id",
        "ix_judgment_treatments_source",
        "ix_judgment_treatments_treatment",
        "ix_judgment_treatments_cited_judgment_id",
        "ix_judgment_treatments_citing_judgment_id",
        "ix_judgment_treatments_citation_id",
    ):
        op.drop_index(index, table_name="judgment_treatments")
    op.drop_table("judgment_treatments")
