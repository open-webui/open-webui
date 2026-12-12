"""add team tables

Revision ID: 96798982c779
Revises: 59d393357c0c
Create Date: 2026-12-03 01:35:42

Teams are user-managed sets of people that items can be shared with. They are kept apart
from groups, which stay admin-only and carry permissions. A team may sit under a parent team, and may have a short
identifier (like a Jira project key) that is unique across teams. Its permissions record which actions
owners have opened to all members. A public team can be found and joined by anyone who can see its parent; a
private one only by invitation.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '96798982c779'
down_revision: str | None = '59d393357c0c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())

    if 'team' not in existing_tables:
        op.create_table(
            'team',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column(
                'parent_id',
                sa.Text(),
                sa.ForeignKey('team.id', name='fk_team_parent', ondelete='SET NULL'),
                nullable=True,
            ),
            sa.Column('user_id', sa.Text(), nullable=False),
            sa.Column('name', sa.Text(), nullable=False),
            sa.Column('identifier', sa.Text(), nullable=True),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('is_private', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('permissions', sa.JSON(), nullable=True),
            sa.Column('data', sa.JSON(), nullable=True),
            sa.Column('meta', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
            sa.Column('updated_at', sa.BigInteger(), nullable=False),
            sa.Column('archived_at', sa.BigInteger(), nullable=True),
            sa.Column('archived_by', sa.Text(), nullable=True),
            sa.Column('deleted_at', sa.BigInteger(), nullable=True),
            sa.Column('deleted_by', sa.Text(), nullable=True),
            sa.UniqueConstraint('identifier', name='uq_team_identifier'),
        )
        op.create_index('ix_team_parent_id', 'team', ['parent_id'])

    if 'team_member' not in existing_tables:
        op.create_table(
            'team_member',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('team_id', sa.Text(), sa.ForeignKey('team.id', ondelete='CASCADE'), nullable=False),
            sa.Column('user_id', sa.Text(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
            sa.Column('role', sa.Text(), nullable=False, server_default='member'),
            sa.Column('status', sa.Text(), nullable=True),
            sa.Column('invited_at', sa.BigInteger(), nullable=True),
            sa.Column('invited_by', sa.Text(), nullable=True),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
            sa.Column('updated_at', sa.BigInteger(), nullable=False),
            sa.UniqueConstraint('team_id', 'user_id', name='uq_team_member_team_user'),
        )
        op.create_index('ix_team_member_user_id_team_id', 'team_member', ['user_id', 'team_id'])


def downgrade() -> None:
    op.drop_index('ix_team_member_user_id_team_id', table_name='team_member')
    op.drop_table('team_member')
    op.drop_index('ix_team_parent_id', table_name='team')
    op.drop_table('team')
