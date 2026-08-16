"""issue authority links

The authority edge: a litigation issue records the statutes, rules and
judgments that bear on it, with the proposition each authority stands for
on that issue. Links point at the corpus where the authority has been
ingested; a citation-only link (authority_type other) records authorities
that have not been ingested yet. This completes the issue -> authority
half of the case chain the agent walks.

Revision ID: 20260815_0035
Revises: 20260815_0034
Create Date: 2026-08-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '20260815_0035'
down_revision: Union[str, None] = '20260815_0034'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'issue_authority_links',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('issue_id', sa.Uuid(), nullable=False),
        sa.Column('authority_type', sa.Enum('STATUTE', 'RULE', 'JUDGMENT', 'CONSTITUTION', 'PROCEDURE', 'OTHER', name='issueauthoritytype', native_enum=False), nullable=False),
        sa.Column('statute_section_id', sa.Uuid(), nullable=True),
        sa.Column('judgment_id', sa.Uuid(), nullable=True),
        sa.Column('citation', sa.String(length=500), nullable=True),
        sa.Column('proposition', sa.Text(), nullable=False),
        sa.Column('source_url', sa.Text(), nullable=True),
        sa.Column('verified', sa.Boolean(), nullable=False),
        sa.Column('created_by_membership_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['litigation_issues.id'], name=op.f('fk_issue_authority_links_issue_id_litigation_issues'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['judgment_id'], ['judgments.id'], name=op.f('fk_issue_authority_links_judgment_id_judgments'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['statute_section_id'], ['statute_sections.id'], name=op.f('fk_issue_authority_links_statute_section_id_statute_sections'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_membership_id'], ['organization_memberships.id'], name=op.f('fk_issue_authority_links_created_by_membership_id_organization_memberships'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_issue_authority_links')),
    )
    op.create_index(op.f('ix_issue_authority_links_issue_id'), 'issue_authority_links', ['issue_id'])
    op.create_index(op.f('ix_issue_authority_links_authority_type'), 'issue_authority_links', ['authority_type'])
    op.create_index(op.f('ix_issue_authority_links_statute_section_id'), 'issue_authority_links', ['statute_section_id'])
    op.create_index(op.f('ix_issue_authority_links_judgment_id'), 'issue_authority_links', ['judgment_id'])
    op.create_index(op.f('ix_issue_authority_links_citation'), 'issue_authority_links', ['citation'])
    op.create_index(op.f('ix_issue_authority_links_verified'), 'issue_authority_links', ['verified'])


def downgrade() -> None:
    op.drop_index(op.f('ix_issue_authority_links_verified'), table_name='issue_authority_links')
    op.drop_index(op.f('ix_issue_authority_links_citation'), table_name='issue_authority_links')
    op.drop_index(op.f('ix_issue_authority_links_judgment_id'), table_name='issue_authority_links')
    op.drop_index(op.f('ix_issue_authority_links_statute_section_id'), table_name='issue_authority_links')
    op.drop_index(op.f('ix_issue_authority_links_authority_type'), table_name='issue_authority_links')
    op.drop_index(op.f('ix_issue_authority_links_issue_id'), table_name='issue_authority_links')
    op.drop_table('issue_authority_links')
