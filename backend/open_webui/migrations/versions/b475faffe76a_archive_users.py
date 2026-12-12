"""archive users

Revision ID: b475faffe76a
Revises: 3b7e1c9a5f20
Create Date: 2026-12-12 00:00:00

Add archived_at and archived_by to user, and drop auth.active: nothing ever set it false, and
archived_at is what now keeps a user out.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b475faffe76a'
down_revision: str | None = '3b7e1c9a5f20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    user_cols = {c['name'] for c in inspector.get_columns('user')}
    if 'archived_at' not in user_cols:
        op.add_column('user', sa.Column('archived_at', sa.BigInteger(), nullable=True))
    if 'archived_by' not in user_cols:
        op.add_column('user', sa.Column('archived_by', sa.Text(), nullable=True))
    if 'active' in {c['name'] for c in inspector.get_columns('auth')}:
        # Batch mode rebuilds the table where SQLite can't drop a column itself.
        with op.batch_alter_table('auth') as batch:
            batch.drop_column('active')


def downgrade() -> None:
    with op.batch_alter_table('auth') as batch:
        batch.add_column(sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=True))
    op.drop_column('user', 'archived_by')
    op.drop_column('user', 'archived_at')
