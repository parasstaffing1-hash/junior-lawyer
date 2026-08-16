"""matter applications

Interlocutory applications and petitions are first-class rows on a matter:
stay, ad interim injunction, exemption, condonation, amendment, substituted
service and the rest each carry a next date that drives the agent's "what is
due" picture and the filing-readiness checks.

Revision ID: 20260815_0038
Revises: 20260815_0037
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0038'
down_revision: Union[str, None] = '20260815_0037'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'matter_applications',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('matter_id', sa.Uuid(), nullable=False),
        sa.Column('application_type', sa.String(length=160), nullable=False),
        sa.Column('title', sa.String(length=350), nullable=False),
        sa.Column('filed_on', sa.Date(), nullable=True),
        sa.Column('status', sa.Enum('DRAFT', 'FILED', 'PENDING', 'LISTED', 'ALLOWED', 'DISMISSED', 'WITHDRAWN', name='matterapplicationstatus', native_enum=False), nullable=False),
        sa.Column('relief_sought', sa.Text(), nullable=True),
        sa.Column('next_date', sa.Date(), nullable=True),
        sa.Column('court_name', sa.String(length=300), nullable=True),
        sa.Column('source_document_id', sa.Uuid(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['matter_id'], ['matters.id'], name=op.f('fk_matter_applications_matter_id_matters'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_document_id'], ['documents.id'], name=op.f('fk_matter_applications_source_document_id_documents'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_matter_applications')),
    )
    op.create_index(op.f('ix_matter_applications_matter_id'), 'matter_applications', ['matter_id'])
    op.create_index(op.f('ix_matter_applications_application_type'), 'matter_applications', ['application_type'])
    op.create_index(op.f('ix_matter_applications_status'), 'matter_applications', ['status'])
    op.create_index(op.f('ix_matter_applications_filed_on'), 'matter_applications', ['filed_on'])
    op.create_index(op.f('ix_matter_applications_next_date'), 'matter_applications', ['next_date'])
    op.create_index(op.f('ix_matter_applications_source_document_id'), 'matter_applications', ['source_document_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_matter_applications_source_document_id'), table_name='matter_applications')
    op.drop_index(op.f('ix_matter_applications_next_date'), table_name='matter_applications')
    op.drop_index(op.f('ix_matter_applications_filed_on'), table_name='matter_applications')
    op.drop_index(op.f('ix_matter_applications_status'), table_name='matter_applications')
    op.drop_index(op.f('ix_matter_applications_application_type'), table_name='matter_applications')
    op.drop_index(op.f('ix_matter_applications_matter_id'), table_name='matter_applications')
    op.drop_table('matter_applications')
