"""Regulatory change alert tables.

Revision ID: 20260815_0048
Revises: 20260815_0047
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0048"
down_revision: Union[str, None] = "20260815_0047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "regulatory_watches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=True),
        sa.Column("source_kind", sa.String(length=30), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("label", sa.String(length=350), nullable=False),
        sa.Column("status", sa.Enum("ACTIVE", "PAUSED", "CLOSED", name="regulatorywatchstatus", native_enum=False), nullable=False, server_default=sa.text("'active'")),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("config_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_regulatory_watches_matter_id_matters"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_regulatory_watches_organization_id_organizations"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regulatory_watches")),
        sa.UniqueConstraint("organization_id", "source_kind", "source_id", name=op.f("uq_regulatory_watch_org_source")),
    )
    op.create_index(op.f("ix_regulatory_watches_organization_id"), "regulatory_watches", ["organization_id"])
    op.create_index(op.f("ix_regulatory_watches_matter_id"), "regulatory_watches", ["matter_id"])
    op.create_index(op.f("ix_regulatory_watches_source_kind"), "regulatory_watches", ["source_kind"])
    op.create_index(op.f("ix_regulatory_watches_source_id"), "regulatory_watches", ["source_id"])
    op.create_index(op.f("ix_regulatory_watches_status"), "regulatory_watches", ["status"])
    op.create_index(op.f("ix_regulatory_watches_last_checked_at"), "regulatory_watches", ["last_checked_at"])

    op.create_table(
        "regulatory_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("watch_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=True),
        sa.Column("change_kind", sa.Enum("AMENDMENT", "NOTIFICATION", "NEW_JUDGMENT", "REPEAL", name="regulatorychangekind", native_enum=False), nullable=False),
        sa.Column("severity", sa.Enum("INFO", "MEDIUM", "HIGH", name="regulatorychangeseverity", native_enum=False), nullable=False, server_default=sa.text("'info'")),
        sa.Column("status", sa.Enum("NEW", "SEEN", "DISMISSED", name="regulatorychangestatus", native_enum=False), nullable=False, server_default=sa.text("'new'")),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("detail_text", sa.Text(), nullable=True),
        sa.Column("source_kind", sa.String(length=30), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("source_label", sa.String(length=350), nullable=True),
        sa.Column("dedupe_key", sa.String(length=200), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_regulatory_changes_matter_id_matters"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_regulatory_changes_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["watch_id"], ["regulatory_watches.id"], name=op.f("fk_regulatory_changes_watch_id_regulatory_watches"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regulatory_changes")),
        sa.UniqueConstraint("watch_id", "dedupe_key", name=op.f("uq_regulatory_change_watch_dedupe")),
    )
    op.create_index(op.f("ix_regulatory_changes_organization_id"), "regulatory_changes", ["organization_id"])
    op.create_index(op.f("ix_regulatory_changes_watch_id"), "regulatory_changes", ["watch_id"])
    op.create_index(op.f("ix_regulatory_changes_matter_id"), "regulatory_changes", ["matter_id"])
    op.create_index(op.f("ix_regulatory_changes_change_kind"), "regulatory_changes", ["change_kind"])
    op.create_index(op.f("ix_regulatory_changes_severity"), "regulatory_changes", ["severity"])
    op.create_index(op.f("ix_regulatory_changes_status"), "regulatory_changes", ["status"])
    op.create_index(op.f("ix_regulatory_changes_source_kind"), "regulatory_changes", ["source_kind"])
    op.create_index(op.f("ix_regulatory_changes_source_id"), "regulatory_changes", ["source_id"])
    op.create_index(op.f("ix_regulatory_changes_dedupe_key"), "regulatory_changes", ["dedupe_key"])
    op.create_index(op.f("ix_regulatory_changes_detected_at"), "regulatory_changes", ["detected_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_regulatory_changes_detected_at"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_dedupe_key"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_source_id"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_source_kind"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_status"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_severity"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_change_kind"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_matter_id"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_watch_id"), table_name="regulatory_changes")
    op.drop_index(op.f("ix_regulatory_changes_organization_id"), table_name="regulatory_changes")
    op.drop_table("regulatory_changes")
    op.drop_index(op.f("ix_regulatory_watches_last_checked_at"), table_name="regulatory_watches")
    op.drop_index(op.f("ix_regulatory_watches_status"), table_name="regulatory_watches")
    op.drop_index(op.f("ix_regulatory_watches_source_id"), table_name="regulatory_watches")
    op.drop_index(op.f("ix_regulatory_watches_source_kind"), table_name="regulatory_watches")
    op.drop_index(op.f("ix_regulatory_watches_matter_id"), table_name="regulatory_watches")
    op.drop_index(op.f("ix_regulatory_watches_organization_id"), table_name="regulatory_watches")
    op.drop_table("regulatory_watches")
