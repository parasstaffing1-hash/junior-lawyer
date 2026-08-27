"""Due-diligence data room tables.

Revision ID: 20260815_0049
Revises: 20260815_0048
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0049"
down_revision: Union[str, None] = "20260815_0048"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "data_rooms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=350), nullable=False),
        sa.Column("status", sa.Enum("OPEN", "CLOSED", name="dataroomstatus", native_enum=False), nullable=False, server_default=sa.text("'open'")),
        sa.Column("summary_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_data_rooms_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_data_rooms_organization_id_organizations"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_rooms")),
    )
    op.create_index(op.f("ix_data_rooms_organization_id"), "data_rooms", ["organization_id"])
    op.create_index(op.f("ix_data_rooms_matter_id"), "data_rooms", ["matter_id"])
    op.create_index(op.f("ix_data_rooms_status"), "data_rooms", ["status"])

    op.create_table(
        "data_room_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content_text", sa.Text(), nullable=True),
        sa.Column("language", sa.String(length=20), nullable=True),
        sa.Column("red_flags_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("findings_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_data_room_documents_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["room_id"], ["data_rooms.id"], name=op.f("fk_data_room_documents_room_id_data_rooms"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_room_documents")),
        sa.UniqueConstraint("room_id", "sha256", name=op.f("uq_data_room_doc_sha")),
    )
    op.create_index(op.f("ix_data_room_documents_room_id"), "data_room_documents", ["room_id"])
    op.create_index(op.f("ix_data_room_documents_matter_id"), "data_room_documents", ["matter_id"])
    op.create_index(op.f("ix_data_room_documents_sha256"), "data_room_documents", ["sha256"])
    op.create_index(op.f("ix_data_room_documents_language"), "data_room_documents", ["language"])


def downgrade() -> None:
    op.drop_index(op.f("ix_data_room_documents_language"), table_name="data_room_documents")
    op.drop_index(op.f("ix_data_room_documents_sha256"), table_name="data_room_documents")
    op.drop_index(op.f("ix_data_room_documents_matter_id"), table_name="data_room_documents")
    op.drop_index(op.f("ix_data_room_documents_room_id"), table_name="data_room_documents")
    op.drop_table("data_room_documents")
    op.drop_index(op.f("ix_data_rooms_status"), table_name="data_rooms")
    op.drop_index(op.f("ix_data_rooms_matter_id"), table_name="data_rooms")
    op.drop_index(op.f("ix_data_rooms_organization_id"), table_name="data_rooms")
    op.drop_table("data_rooms")
