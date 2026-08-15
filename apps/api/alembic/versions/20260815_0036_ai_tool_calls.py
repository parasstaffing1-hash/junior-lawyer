"""ai run tool calls

The AI layer can now call the deterministic engines as tools. Every call the
model makes on a run is recorded so a reviewer can see which engine produced
which figure, and what it returned.

Revision ID: 20260815_0036
Revises: 20260815_0035
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0036'
down_revision: Union[str, None] = '20260815_0035'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ai_runs', sa.Column('tool_calls_json', sa.JSON(), nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column('ai_runs', 'tool_calls_json')
