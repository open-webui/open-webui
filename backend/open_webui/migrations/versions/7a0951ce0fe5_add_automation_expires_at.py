"""add automation expires_at

Revision ID: 7a0951ce0fe5
Revises: 68fed817af47
Create Date: 2026-11-30 22:31:15

An automation never runs again after expires_at (epoch nanoseconds).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7a0951ce0fe5'
down_revision: str | None = '68fed817af47'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('automation', sa.Column('expires_at', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column('automation', 'expires_at')
