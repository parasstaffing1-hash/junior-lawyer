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
    # batch_alter_table: SQLite cannot ALTER COLUMN directly (it has no such
    # statement), so the batch wrapper recreates the table there; Postgres
    # applies the ALTER directly. A bare op.alter_column fails on SQLite with
    # "near \"ALTER\": syntax error".
    with op.batch_alter_table('agent_runs') as batch_op:
        batch_op.alter_column('recipe', type_=sa.String(length=120), existing_type=sa.String(length=40))


def downgrade() -> None:
    with op.batch_alter_table('agent_runs') as batch_op:
        batch_op.alter_column('recipe', type_=sa.String(length=40), existing_type=sa.String(length=120))
