"""procedure pack match terms

Packs can now carry the terms that identify when they apply (the Judicex
workflow-pack pattern: profiles matched by fact and document terms). The
matter layer scores packs against recorded facts and titles so the right
procedure pack surfaces without the lawyer remembering its code.

Revision ID: 20260815_0037
Revises: 20260815_0036
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0037'
down_revision: Union[str, None] = '20260815_0036'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('procedure_packs', sa.Column('match_terms_json', sa.JSON(), nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column('procedure_packs', 'match_terms_json')
