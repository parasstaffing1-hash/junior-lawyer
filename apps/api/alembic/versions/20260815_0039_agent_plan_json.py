"""agent plan json

Planning mode: a PLANNED run has no fixed recipe — the model proposes an
ordered step list, the executor validates it against the catalogue before
running anything, and the run records the plan it executed. The column is
empty for fixed recipes.

Revision ID: 20260815_0039
Revises: 20260815_0038
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0039'
down_revision: Union[str, None] = '20260815_0038'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('agent_runs', sa.Column('plan_json', sa.JSON(), nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column('agent_runs', 'plan_json')
