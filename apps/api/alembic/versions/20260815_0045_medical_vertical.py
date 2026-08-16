"""Medical vertical tables.

Revision ID: 20260815_0045
Revises: 20260815_0044
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0045"
down_revision: Union[str, None] = "20260815_0044"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "medical_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("record_type", sa.Enum("DISCHARGE_SUMMARY", "PRESCRIPTION", "BILL", "IMAGING", "LAB_REPORT", "DISABILITY_CERTIFICATE", "OTHER", name="medicalrecordkind", native_enum=False), nullable=False),
        sa.Column("facility", sa.String(length=350), nullable=True),
        sa.Column("doctor", sa.String(length=250), nullable=True),
        sa.Column("service_date", sa.Date(), nullable=True),
        sa.Column("admitted_on", sa.Date(), nullable=True),
        sa.Column("discharged_on", sa.Date(), nullable=True),
        sa.Column("diagnosis_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("medications_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("procedures_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("total_cost", sa.Numeric(16, 2), nullable=True),
        sa.Column("currency", sa.String(length=12), nullable=False, server_default=sa.text("'INR'")),
        sa.Column("confidence", sa.Float(), nullable=False, server_default=sa.text("0.5")),
        sa.Column("flags_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], name=op.f("fk_medical_records_document_id_documents"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_medical_records_matter_id_matters"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_medical_records")),
        sa.UniqueConstraint("matter_id", "document_id", name=op.f("uq_medical_record_matter_document")),
    )
    op.create_index(op.f("ix_medical_records_matter_id"), "medical_records", ["matter_id"])
    op.create_index(op.f("ix_medical_records_document_id"), "medical_records", ["document_id"])
    op.create_index(op.f("ix_medical_records_record_type"), "medical_records", ["record_type"])
    op.create_index(op.f("ix_medical_records_facility"), "medical_records", ["facility"])
    op.create_index(op.f("ix_medical_records_service_date"), "medical_records", ["service_date"])

    op.create_table(
        "medical_injuries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("body_part", sa.String(length=160), nullable=True),
        sa.Column("severity", sa.String(length=40), nullable=False, server_default=sa.text("'moderate'")),
        sa.Column("pre_existing", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("causation_notes", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_medical_injuries_matter_id_matters"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_medical_injuries")),
        sa.UniqueConstraint("matter_id", "code", name=op.f("uq_medical_injury_matter_code")),
    )
    op.create_index(op.f("ix_medical_injuries_matter_id"), "medical_injuries", ["matter_id"])
    op.create_index(op.f("ix_medical_injuries_code"), "medical_injuries", ["code"])
    op.create_index(op.f("ix_medical_injuries_severity"), "medical_injuries", ["severity"])

    op.create_table(
        "treatment_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("injury_id", sa.Uuid(), nullable=False),
        sa.Column("record_id", sa.Uuid(), nullable=False),
        sa.Column("basis", sa.String(length=80), nullable=False, server_default=sa.text("'temporal'")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["injury_id"], ["medical_injuries.id"], name=op.f("fk_treatment_links_injury_id_medical_injuries"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_treatment_links_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["record_id"], ["medical_records.id"], name=op.f("fk_treatment_links_record_id_medical_records"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_treatment_links")),
        sa.UniqueConstraint("matter_id", "injury_id", "record_id", name=op.f("uq_treatment_link_matter_injury_record")),
    )
    op.create_index(op.f("ix_treatment_links_matter_id"), "treatment_links", ["matter_id"])
    op.create_index(op.f("ix_treatment_links_injury_id"), "treatment_links", ["injury_id"])
    op.create_index(op.f("ix_treatment_links_record_id"), "treatment_links", ["record_id"])
    op.create_index(op.f("ix_treatment_links_basis"), "treatment_links", ["basis"])

    op.create_table(
        "medical_chronology",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("record_id", sa.Uuid(), nullable=True),
        sa.Column("event_key", sa.String(length=160), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=True),
        sa.Column("category", sa.String(length=80), nullable=False, server_default=sa.text("'treatment'")),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_medical_chronology_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["record_id"], ["medical_records.id"], name=op.f("fk_medical_chronology_record_id_medical_records"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_medical_chronology")),
        sa.UniqueConstraint("matter_id", "event_key", name=op.f("uq_medical_chronology_matter_event")),
    )
    op.create_index(op.f("ix_medical_chronology_matter_id"), "medical_chronology", ["matter_id"])
    op.create_index(op.f("ix_medical_chronology_record_id"), "medical_chronology", ["record_id"])
    op.create_index(op.f("ix_medical_chronology_event_key"), "medical_chronology", ["event_key"])
    op.create_index(op.f("ix_medical_chronology_event_date"), "medical_chronology", ["event_date"])
    op.create_index(op.f("ix_medical_chronology_category"), "medical_chronology", ["category"])

    op.create_table(
        "medical_gaps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=True),
        sa.Column("to_date", sa.Date(), nullable=True),
        sa.Column("severity", sa.Enum("INFO", "WARNING", "CRITICAL", name="gapseverity", native_enum=False), nullable=False, server_default=sa.text("'WARNING'")),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_medical_gaps_matter_id_matters"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_medical_gaps")),
    )
    op.create_index(op.f("ix_medical_gaps_matter_id"), "medical_gaps", ["matter_id"])
    op.create_index(op.f("ix_medical_gaps_severity"), "medical_gaps", ["severity"])

    op.create_table(
        "damages_ledger",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("matter_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.Enum("MEDICAL_COST", "FUTURE_MEDICAL", "LOST_INCOME", "LOST_EARNING_CAPACITY", "TRANSPORT", "ATTENDANT", "PAIN_AND_SUFFERING", "OTHER", name="damagescategory", native_enum=False), nullable=False),
        sa.Column("amount", sa.Numeric(16, 2), nullable=False),
        sa.Column("currency", sa.String(length=12), nullable=False, server_default=sa.text("'INR'")),
        sa.Column("basis", sa.String(length=120), nullable=False, server_default=sa.text("'manual'")),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("source_record_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["matters.id"], name=op.f("fk_damages_ledger_matter_id_matters"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_record_id"], ["medical_records.id"], name=op.f("fk_damages_ledger_source_record_id_medical_records"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_damages_ledger")),
        sa.UniqueConstraint("matter_id", "category", "source_record_id", name=op.f("uq_damages_ledger_matter_cat_source")),
    )
    op.create_index(op.f("ix_damages_ledger_matter_id"), "damages_ledger", ["matter_id"])
    op.create_index(op.f("ix_damages_ledger_category"), "damages_ledger", ["category"])
    op.create_index(op.f("ix_damages_ledger_source_record_id"), "damages_ledger", ["source_record_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_damages_ledger_source_record_id"), table_name="damages_ledger")
    op.drop_index(op.f("ix_damages_ledger_category"), table_name="damages_ledger")
    op.drop_index(op.f("ix_damages_ledger_matter_id"), table_name="damages_ledger")
    op.drop_table("damages_ledger")
    op.drop_index(op.f("ix_medical_gaps_severity"), table_name="medical_gaps")
    op.drop_index(op.f("ix_medical_gaps_matter_id"), table_name="medical_gaps")
    op.drop_table("medical_gaps")
    op.drop_index(op.f("ix_medical_chronology_category"), table_name="medical_chronology")
    op.drop_index(op.f("ix_medical_chronology_event_date"), table_name="medical_chronology")
    op.drop_index(op.f("ix_medical_chronology_event_key"), table_name="medical_chronology")
    op.drop_index(op.f("ix_medical_chronology_record_id"), table_name="medical_chronology")
    op.drop_index(op.f("ix_medical_chronology_matter_id"), table_name="medical_chronology")
    op.drop_table("medical_chronology")
    op.drop_index(op.f("ix_treatment_links_basis"), table_name="treatment_links")
    op.drop_index(op.f("ix_treatment_links_record_id"), table_name="treatment_links")
    op.drop_index(op.f("ix_treatment_links_injury_id"), table_name="treatment_links")
    op.drop_index(op.f("ix_treatment_links_matter_id"), table_name="treatment_links")
    op.drop_table("treatment_links")
    op.drop_index(op.f("ix_medical_injuries_severity"), table_name="medical_injuries")
    op.drop_index(op.f("ix_medical_injuries_code"), table_name="medical_injuries")
    op.drop_index(op.f("ix_medical_injuries_matter_id"), table_name="medical_injuries")
    op.drop_table("medical_injuries")
    op.drop_index(op.f("ix_medical_records_service_date"), table_name="medical_records")
    op.drop_index(op.f("ix_medical_records_facility"), table_name="medical_records")
    op.drop_index(op.f("ix_medical_records_record_type"), table_name="medical_records")
    op.drop_index(op.f("ix_medical_records_document_id"), table_name="medical_records")
    op.drop_index(op.f("ix_medical_records_matter_id"), table_name="medical_records")
    op.drop_table("medical_records")
