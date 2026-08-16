"""filing packages

The filing-readiness bridge: a package enumerates the requirements a filing
needs (jurisdiction, limitation, parties, pleadings, annexures, court fee,
affidavit), tracks the artifacts that satisfy each, and reports a readiness
percentage with blocking items.

Revision ID: 20260815_0040
Revises: 20260815_0039
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0040'
down_revision: Union[str, None] = '20260815_0039'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'filing_packages',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('matter_id', sa.Uuid(), nullable=False),
        sa.Column('procedure_pack_id', sa.Uuid(), nullable=True),
        sa.Column('title', sa.String(length=350), nullable=False),
        sa.Column('proceeding_type', sa.String(length=160), nullable=False),
        sa.Column('status', sa.Enum('DRAFT', 'IN_PROGRESS', 'READY', 'FILED', 'CLOSED', name='filingpackagestatus', native_enum=False), nullable=False),
        sa.Column('readiness_score', sa.Float(), nullable=False),
        sa.Column('blocking_summary_json', sa.JSON(), nullable=False),
        sa.Column('filed_on', sa.Date(), nullable=True),
        sa.Column('filed_case_number', sa.String(length=160), nullable=True),
        sa.Column('generated_storage_key', sa.String(length=900), nullable=True),
        sa.Column('sha256', sa.String(length=64), nullable=True),
        sa.Column('created_by_user_id', sa.Uuid(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['security_users.id'], name=op.f('fk_filing_packages_created_by_user_id_security_users'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['matter_id'], ['matters.id'], name=op.f('fk_filing_packages_matter_id_matters'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['procedure_pack_id'], ['procedure_packs.id'], name=op.f('fk_filing_packages_procedure_pack_id_procedure_packs'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_filing_packages')),
        sa.UniqueConstraint('matter_id', 'title', name='uq_filing_package_matter_title'),
    )
    op.create_index(op.f('ix_filing_packages_matter_id'), 'filing_packages', ['matter_id'])
    op.create_index(op.f('ix_filing_packages_proceeding_type'), 'filing_packages', ['proceeding_type'])
    op.create_index(op.f('ix_filing_packages_status'), 'filing_packages', ['status'])
    op.create_index(op.f('ix_filing_packages_readiness_score'), 'filing_packages', ['readiness_score'])
    op.create_index(op.f('ix_filing_packages_procedure_pack_id'), 'filing_packages', ['procedure_pack_id'])
    op.create_index(op.f('ix_filing_packages_created_by_user_id'), 'filing_packages', ['created_by_user_id'])
    op.create_index(op.f('ix_filing_packages_sha256'), 'filing_packages', ['sha256'])

    op.create_table(
        'filing_requirements',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('package_id', sa.Uuid(), nullable=False),
        sa.Column('requirement_key', sa.String(length=180), nullable=False),
        sa.Column('kind', sa.Enum('JURISDICTION', 'LIMITATION', 'PARTIES', 'PLEADING', 'ANNEXURE', 'COURT_FEE', 'AFFIDAVIT', 'APPLICATION', 'OTHER', name='filingrequirementkind', native_enum=False), nullable=False),
        sa.Column('title', sa.String(length=350), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('procedure_step_code', sa.String(length=180), nullable=True),
        sa.Column('status', sa.Enum('PENDING', 'SATISFIED', 'BLOCKING', name='filingrequirementstatus', native_enum=False), nullable=False),
        sa.Column('evidence_note', sa.Text(), nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['package_id'], ['filing_packages.id'], name=op.f('fk_filing_requirements_package_id_filing_packages'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_filing_requirements')),
        sa.UniqueConstraint('package_id', 'requirement_key', name='uq_filing_requirement_package_key'),
    )
    op.create_index(op.f('ix_filing_requirements_package_id'), 'filing_requirements', ['package_id'])
    op.create_index(op.f('ix_filing_requirements_requirement_key'), 'filing_requirements', ['requirement_key'])
    op.create_index(op.f('ix_filing_requirements_kind'), 'filing_requirements', ['kind'])
    op.create_index(op.f('ix_filing_requirements_position'), 'filing_requirements', ['position'])
    op.create_index(op.f('ix_filing_requirements_procedure_step_code'), 'filing_requirements', ['procedure_step_code'])
    op.create_index(op.f('ix_filing_requirements_status'), 'filing_requirements', ['status'])

    op.create_table(
        'filing_artifacts',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('requirement_id', sa.Uuid(), nullable=False),
        sa.Column('package_id', sa.Uuid(), nullable=False),
        sa.Column('artifact_key', sa.String(length=180), nullable=False),
        sa.Column('kind', sa.Enum('LEGAL_DRAFT', 'EVIDENCE_BUNDLE', 'COURT_FEE', 'AFFIDAVIT', 'DOCUMENT', 'CALCULATION', 'OTHER', name='filingartifactkind', native_enum=False), nullable=False),
        sa.Column('title', sa.String(length=350), nullable=False),
        sa.Column('source_type', sa.String(length=80), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=True),
        sa.Column('source_label', sa.String(length=500), nullable=True),
        sa.Column('storage_key', sa.String(length=900), nullable=True),
        sa.Column('sha256', sa.String(length=64), nullable=True),
        sa.Column('verified', sa.Boolean(), nullable=False),
        sa.Column('metadata_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['package_id'], ['filing_packages.id'], name=op.f('fk_filing_artifacts_package_id_filing_packages'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['requirement_id'], ['filing_requirements.id'], name=op.f('fk_filing_artifacts_requirement_id_filing_requirements'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_filing_artifacts')),
        sa.UniqueConstraint('requirement_id', 'artifact_key', name='uq_filing_artifact_requirement_key'),
    )
    op.create_index(op.f('ix_filing_artifacts_requirement_id'), 'filing_artifacts', ['requirement_id'])
    op.create_index(op.f('ix_filing_artifacts_artifact_key'), 'filing_artifacts', ['artifact_key'])
    op.create_index(op.f('ix_filing_artifacts_package_id'), 'filing_artifacts', ['package_id'])
    op.create_index(op.f('ix_filing_artifacts_source_id'), 'filing_artifacts', ['source_id'])
    op.create_index(op.f('ix_filing_artifacts_sha256'), 'filing_artifacts', ['sha256'])
    op.create_index(op.f('ix_filing_artifacts_verified'), 'filing_artifacts', ['verified'])
    op.create_index(op.f('ix_filing_artifacts_kind'), 'filing_artifacts', ['kind'])


def downgrade() -> None:
    op.drop_table('filing_artifacts')
    op.drop_table('filing_requirements')
    op.drop_table('filing_packages')
