"""widen agent recipe key

Firm-authored workflows may invent recipe keys longer than the original
40-char limit; the column must hold them.

Revision ID: 20260815_0043
Revises: 20260815_0042
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0043'
down_revision: Union[str, None] = '20260815_0042'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('agent_runs', 'recipe', type_=sa.String(length=120), existing_type=sa.String(length=40))


def downgrade() -> None:
    op.alter_column('agent_runs', 'recipe', type_=sa.String(length=40), existing_type=sa.String(length=120))
