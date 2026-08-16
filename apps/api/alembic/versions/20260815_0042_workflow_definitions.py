"""workflow definitions

Firm-authored recipes: persisted, validated, versioned definitions that reuse
the agent executor's step catalogue. A run stores the recipe key and the
definition records the version that produced it.

Revision ID: 20260815_0042
Revises: 20260815_0041
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0042'
down_revision: Union[str, None] = '20260815_0041'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'workflow_definitions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('created_by_membership_id', sa.Uuid(), nullable=True),
        sa.Column('recipe_key', sa.String(length=120), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=250), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.Enum('DRAFT', 'ACTIVE', 'DEPRECATED', name='workflowstatus', native_enum=False), nullable=False),
        sa.Column('source_recipe', sa.String(length=120), nullable=True),
        sa.Column('run_count', sa.Integer(), nullable=False),
        sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['created_by_membership_id'], ['organization_memberships.id'], name=op.f('fk_workflow_definitions_created_by_membership_id_organization_memberships'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_workflow_definitions_organization_id_organizations'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_workflow_definitions')),
        sa.UniqueConstraint('organization_id', 'recipe_key', 'version', name='uq_workflow_def_org_key_version'),
    )
    op.create_index(op.f('ix_workflow_definitions_organization_id'), 'workflow_definitions', ['organization_id'])
    op.create_index(op.f('ix_workflow_definitions_recipe_key'), 'workflow_definitions', ['recipe_key'])
    op.create_index(op.f('ix_workflow_definitions_version'), 'workflow_definitions', ['version'])
    op.create_index(op.f('ix_workflow_definitions_status'), 'workflow_definitions', ['status'])

    op.create_table(
        'workflow_steps',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('definition_id', sa.Uuid(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('step_key', sa.String(length=120), nullable=False),
        sa.Column('label', sa.String(length=250), nullable=False),
        sa.Column('kind', sa.Enum('DETERMINISTIC', 'AI', name='workflowstepkind', native_enum=False), nullable=False),
        sa.Column('task_type', sa.String(length=80), nullable=True),
        sa.Column('query_template', sa.Text(), nullable=True),
        sa.Column('tools_json', sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column('config_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['definition_id'], ['workflow_definitions.id'], name=op.f('fk_workflow_steps_definition_id_workflow_definitions'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_workflow_steps')),
        sa.UniqueConstraint('definition_id', 'position', name='uq_workflow_step_position'),
    )
    op.create_index(op.f('ix_workflow_steps_definition_id'), 'workflow_steps', ['definition_id'])
    op.create_index(op.f('ix_workflow_steps_position'), 'workflow_steps', ['position'])
    op.create_index(op.f('ix_workflow_steps_step_key'), 'workflow_steps', ['step_key'])
    op.create_index(op.f('ix_workflow_steps_kind'), 'workflow_steps', ['kind'])
    op.create_index(op.f('ix_workflow_steps_enabled'), 'workflow_steps', ['enabled'])


def downgrade() -> None:
    op.drop_table('workflow_steps')
    op.drop_table('workflow_definitions')
