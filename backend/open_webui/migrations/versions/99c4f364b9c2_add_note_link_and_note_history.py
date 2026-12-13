"""add note link and note history

Revision ID: 99c4f364b9c2
Revises: b475faffe76a
Create Date: 2026-12-13 00:00:00

note_link holds one row per link or embed in a note's pages, rebuilt from the page content on
every write, so backlinks and the graph read an index instead of every note. A target is not a
foreign key: a link to a deleted page stays and shows as unresolved.
note_history keeps a page's content as a snapshot when its last editor leaves and before it is
replaced, like the other *_history tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '99c4f364b9c2'
down_revision: str | None = 'b475faffe76a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())

    if 'note_link' not in existing_tables:
        op.create_table(
            'note_link',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('source_note_id', sa.Text(), sa.ForeignKey('note.id', ondelete='CASCADE'), nullable=False),
            sa.Column('source_page_id', sa.Text(), nullable=False),
            sa.Column('source_block_id', sa.Text(), nullable=True),
            sa.Column('target_note_id', sa.Text(), nullable=False),
            sa.Column('target_page_id', sa.Text(), nullable=True),
            sa.Column('target_block_id', sa.Text(), nullable=True),
            sa.Column('kind', sa.Text(), nullable=False),
            sa.Column('context', sa.Text(), nullable=True),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
        )
        op.create_index('ix_note_link_source_note_id', 'note_link', ['source_note_id'])
        op.create_index('ix_note_link_target', 'note_link', ['target_note_id', 'target_page_id'])

    if 'note_history' not in existing_tables:
        op.create_table(
            'note_history',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('note_id', sa.Text(), sa.ForeignKey('note.id', ondelete='CASCADE'), nullable=False),
            sa.Column('page_id', sa.Text(), nullable=False),
            sa.Column('title', sa.Text(), nullable=False),
            sa.Column('snapshot', sa.JSON(), nullable=False),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
        )
        op.create_index(
            'ix_note_history_note_id_page_id_created_at', 'note_history', ['note_id', 'page_id', 'created_at']
        )


def downgrade() -> None:
    op.drop_index('ix_note_history_note_id_page_id_created_at', table_name='note_history')
    op.drop_table('note_history')
    op.drop_index('ix_note_link_target', table_name='note_link')
    op.drop_index('ix_note_link_source_note_id', table_name='note_link')
    op.drop_table('note_link')
