"""add resource_pin table

Revision ID: 7d2f4b9c1e60
Revises: e3b7a1c95d24
Create Date: 2026-12-16 12:00:00

What each user pinned to their sidebar: folders, notes, canvases and artifacts. It replaces pinned_note, whose
rows become pins of type 'note'. Pinned chats stay a column on the chat.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7d2f4b9c1e60'
down_revision: str | None = 'e3b7a1c95d24'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())

    if 'resource_pin' not in tables:
        op.create_table(
            'resource_pin',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('user_id', sa.Text(), nullable=False),
            sa.Column('resource_type', sa.Text(), nullable=False),
            sa.Column('resource_id', sa.Text(), nullable=False),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
            sa.UniqueConstraint('user_id', 'resource_type', 'resource_id', name='uq_resource_pin'),
        )
        op.create_index('ix_resource_pin_resource', 'resource_pin', ['resource_type', 'resource_id'])

    if 'pinned_note' in tables:
        op.execute(
            'INSERT INTO resource_pin (id, user_id, resource_type, resource_id, created_at) '
            "SELECT id, user_id, 'note', note_id, created_at FROM pinned_note"
        )
        op.drop_table('pinned_note')


def downgrade() -> None:
    op.create_table(
        'pinned_note',
        sa.Column('id', sa.Text(), primary_key=True, nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('note_id', sa.Text(), sa.ForeignKey('note.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.BigInteger(), nullable=False),
        sa.UniqueConstraint('user_id', 'note_id', name='uq_pinned_note'),
    )
    op.execute(
        'INSERT INTO pinned_note (id, user_id, note_id, created_at) '
        "SELECT id, user_id, resource_id, created_at FROM resource_pin WHERE resource_type = 'note' "
        'AND resource_id IN (SELECT id FROM note)'
    )
    op.drop_index('ix_resource_pin_resource', table_name='resource_pin')
    op.drop_table('resource_pin')
