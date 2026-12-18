"""add nonce table

Revision ID: a8c3e5f2d917
Revises: 7d2f4b9c1e60
Create Date: 2026-12-17 12:00:00

Keys that may be used once until they expire, where Redis is not configured.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a8c3e5f2d917'
down_revision: str | None = '7d2f4b9c1e60'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if 'nonce' not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            'nonce',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('expires_at', sa.BigInteger(), nullable=False),
        )
        op.create_index('ix_nonce_expires_at', 'nonce', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_nonce_expires_at', table_name='nonce')
    op.drop_table('nonce')
