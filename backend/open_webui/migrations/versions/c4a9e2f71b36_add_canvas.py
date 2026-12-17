"""add canvas

Revision ID: c4a9e2f71b36
Revises: 99c4f364b9c2
Create Date: 2026-12-14 00:00:00

A canvas is a whiteboard beside notes: data holds its nodes and edges in the JSON Canvas shape,
keyed by element id, plus the text search reads. Sharing, tags and comments use the generic
tables with resource_type 'canvas'.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c4a9e2f71b36'
down_revision: str | None = '99c4f364b9c2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if 'canvas' in set(sa.inspect(op.get_bind()).get_table_names()):
        return

    op.create_table(
        'canvas',
        sa.Column('id', sa.Text(), primary_key=True, nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('data', sa.JSON(), nullable=True),
        sa.Column('meta', sa.JSON(), nullable=True),
        sa.Column('folder_id', sa.Text(), nullable=True),
        sa.Column('created_at', sa.BigInteger(), nullable=False),
        sa.Column('updated_at', sa.BigInteger(), nullable=False),
    )
    op.create_index('ix_canvas_user_id', 'canvas', ['user_id'])
    op.create_index('ix_canvas_folder_id', 'canvas', ['folder_id'])


def downgrade() -> None:
    op.drop_index('ix_canvas_folder_id', table_name='canvas')
    op.drop_index('ix_canvas_user_id', table_name='canvas')
    op.drop_table('canvas')
