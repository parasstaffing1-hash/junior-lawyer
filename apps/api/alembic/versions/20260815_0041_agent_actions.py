"""agent actions

The agent may propose concrete next steps against firm systems (add deadline,
create task, draft client update, request document, move matter stage, create
invoice, follow-up), but nothing executes until a lawyer approves. Actions
carry a target service, a verb, and a payload for the service call.

Revision ID: 20260815_0041
Revises: 20260815_0040
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0041'
down_revision: Union[str, None] = '20260815_0040'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'agent_actions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('run_id', sa.Uuid(), nullable=False),
        sa.Column('matter_id', sa.Uuid(), nullable=False),
        sa.Column('step_id', sa.Uuid(), nullable=True),
        sa.Column('action_type', sa.Enum('ADD_DEADLINE', 'CREATE_TASK', 'DRAFT_CLIENT_UPDATE', 'REQUEST_DOCUMENT', 'UPDATE_MATTER_STAGE', 'CREATE_INVOICE', 'CREATE_FOLLOW_UP', 'CREATE_HEARING', 'CREATE_APPLICATION', name='agentactiontype', native_enum=False), nullable=False),
        sa.Column('title', sa.String(length=350), nullable=False),
        sa.Column('rationale', sa.Text(), nullable=True),
        sa.Column('target_service', sa.String(length=120), nullable=False),
        sa.Column('payload_json', sa.JSON(), nullable=False),
        sa.Column('status', sa.Enum('PENDING', 'APPROVED', 'REJECTED', 'EXECUTED', 'FAILED', 'CANCELLED', name='agentactionstatus', native_enum=False), nullable=False),
        sa.Column('result_json', sa.JSON(), nullable=False),
        sa.Column('approved_by', sa.String(length=250), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('executed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('metadata_json', sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['matter_id'], ['matters.id'], name=op.f('fk_agent_actions_matter_id_matters'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['run_id'], ['agent_runs.id'], name=op.f('fk_agent_actions_run_id_agent_runs'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['step_id'], ['agent_steps.id'], name=op.f('fk_agent_actions_step_id_agent_steps'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_actions')),
    )
    op.create_index(op.f('ix_agent_actions_run_id'), 'agent_actions', ['run_id'])
    op.create_index(op.f('ix_agent_actions_matter_id'), 'agent_actions', ['matter_id'])
    op.create_index(op.f('ix_agent_actions_step_id'), 'agent_actions', ['step_id'])
    op.create_index(op.f('ix_agent_actions_action_type'), 'agent_actions', ['action_type'])
    op.create_index(op.f('ix_agent_actions_target_service'), 'agent_actions', ['target_service'])
    op.create_index(op.f('ix_agent_actions_status'), 'agent_actions', ['status'])


def downgrade() -> None:
    op.drop_table('agent_actions')
