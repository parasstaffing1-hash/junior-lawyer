"""Judge and court intelligence tables.

Revision ID: 20260815_0044
Revises: 20260815_0043
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0044"
down_revision: Union[str, None] = "20260815_0043"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "judge_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("normalized_name", sa.String(length=300), nullable=False),
        sa.Column("court_name", sa.String(length=350), nullable=False),
        sa.Column("court_level", sa.String(length=100), nullable=True),
        sa.Column("status", sa.Enum("BUILDING", "VERIFIED", "STALE", name="judgeprofilestatus", native_enum=False), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("matters_appeared", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("matters_ongoing", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("matters_closed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("disposals", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("adjournment_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("stats_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("sources_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_judge_profiles_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_judge_profiles")),
        sa.UniqueConstraint(
            "organization_id",
            "normalized_name",
            "court_name",
            name=op.f("uq_judge_profile_org_name_court"),
        ),
    )
    op.create_index(
        op.f("ix_judge_profiles_organization_id"), "judge_profiles", ["organization_id"]
    )
    op.create_index(op.f("ix_judge_profiles_name"), "judge_profiles", ["name"])
    op.create_index(
        op.f("ix_judge_profiles_normalized_name"), "judge_profiles", ["normalized_name"]
    )
    op.create_index(op.f("ix_judge_profiles_court_name"), "judge_profiles", ["court_name"])
    op.create_index(op.f("ix_judge_profiles_court_level"), "judge_profiles", ["court_level"])
    op.create_index(op.f("ix_judge_profiles_status"), "judge_profiles", ["status"])
    op.create_index(op.f("ix_judge_profiles_verified"), "judge_profiles", ["verified"])

    op.create_table(
        "judge_citation_aggregates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("judge_profile_id", sa.Uuid(), nullable=False),
        sa.Column("citation_key", sa.String(length=220), nullable=False),
        sa.Column("citation_label", sa.String(length=500), nullable=False),
        sa.Column("authority_type", sa.String(length=40), nullable=False),
        sa.Column("statute_section_id", sa.Uuid(), nullable=True),
        sa.Column("judgment_id", sa.Uuid(), nullable=True),
        sa.Column("times_cited", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("matters_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["judge_profile_id"],
            ["judge_profiles.id"],
            name=op.f("fk_judge_citation_aggregates_judge_profile_id_judge_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_judge_citation_aggregates")),
        sa.UniqueConstraint(
            "judge_profile_id",
            "citation_key",
            name=op.f("uq_judge_citation_aggregate"),
        ),
    )
    op.create_index(
        op.f("ix_judge_citation_aggregates_judge_profile_id"),
        "judge_citation_aggregates",
        ["judge_profile_id"],
    )
    op.create_index(
        op.f("ix_judge_citation_aggregates_citation_key"),
        "judge_citation_aggregates",
        ["citation_key"],
    )
    op.create_index(
        op.f("ix_judge_citation_aggregates_authority_type"),
        "judge_citation_aggregates",
        ["authority_type"],
    )
    op.create_index(
        op.f("ix_judge_citation_aggregates_statute_section_id"),
        "judge_citation_aggregates",
        ["statute_section_id"],
    )
    op.create_index(
        op.f("ix_judge_citation_aggregates_judgment_id"),
        "judge_citation_aggregates",
        ["judgment_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_judge_citation_aggregates_judgment_id"),
        table_name="judge_citation_aggregates",
    )
    op.drop_index(
        op.f("ix_judge_citation_aggregates_statute_section_id"),
        table_name="judge_citation_aggregates",
    )
    op.drop_index(
        op.f("ix_judge_citation_aggregates_authority_type"),
        table_name="judge_citation_aggregates",
    )
    op.drop_index(
        op.f("ix_judge_citation_aggregates_citation_key"),
        table_name="judge_citation_aggregates",
    )
    op.drop_index(
        op.f("ix_judge_citation_aggregates_judge_profile_id"),
        table_name="judge_citation_aggregates",
    )
    op.drop_table("judge_citation_aggregates")
    op.drop_index(op.f("ix_judge_profiles_verified"), table_name="judge_profiles")
    op.drop_index(op.f("ix_judge_profiles_status"), table_name="judge_profiles")
    op.drop_index(op.f("ix_judge_profiles_court_level"), table_name="judge_profiles")
    op.drop_index(op.f("ix_judge_profiles_court_name"), table_name="judge_profiles")
    op.drop_index(op.f("ix_judge_profiles_normalized_name"), table_name="judge_profiles")
    op.drop_index(op.f("ix_judge_profiles_name"), table_name="judge_profiles")
    op.drop_index(op.f("ix_judge_profiles_organization_id"), table_name="judge_profiles")
    op.drop_table("judge_profiles")
