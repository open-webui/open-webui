"""add feedback updated_at index

Revision ID: 2aa4641dc32b
Revises: 7d2f4b9c1e60
Create Date: 2026-12-17 12:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = '2aa4641dc32b'
down_revision: str | None = '7d2f4b9c1e60'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index('ix_feedback_updated_at', 'feedback', ['updated_at'])


def downgrade() -> None:
    op.drop_index('ix_feedback_updated_at', table_name='feedback')
