"""archive users

Revision ID: b475faffe76a
Revises: 3b7e1c9a5f20
Create Date: 2026-12-12 00:00:00

Add archived_at and archived_by to user, archive any inactive auth rows, and drop auth.active.
"""

import time
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b475faffe76a'
down_revision: str | None = '3b7e1c9a5f20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

user = sa.table(
    'user',
    sa.column('id', sa.Text()),
    sa.column('archived_at', sa.BigInteger()),
)
auth = sa.table(
    'auth',
    sa.column('id', sa.Text()),
    sa.column('active', sa.Boolean()),
)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    user_cols = {c['name'] for c in inspector.get_columns('user')}
    if 'archived_at' not in user_cols:
        op.add_column('user', sa.Column('archived_at', sa.BigInteger(), nullable=True))
    if 'archived_by' not in user_cols:
        op.add_column('user', sa.Column('archived_by', sa.Text(), nullable=True))
    if 'active' in {c['name'] for c in inspector.get_columns('auth')}:
        op.execute(
            sa.update(user)
            .where(
                user.c.archived_at.is_(None),
                user.c.id.in_(sa.select(auth.c.id).where(auth.c.active.is_not(True))),
            )
            .values(archived_at=int(time.time()))
        )
        # Batch mode rebuilds the table where SQLite can't drop a column itself.
        with op.batch_alter_table('auth') as batch:
            batch.drop_column('active')


def downgrade() -> None:
    with op.batch_alter_table('auth') as batch:
        batch.add_column(sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=True))
    op.execute(
        sa.update(auth)
        .where(auth.c.id.in_(sa.select(user.c.id).where(user.c.archived_at.is_not(None))))
        .values(active=sa.false())
    )
    op.drop_column('user', 'archived_by')
    op.drop_column('user', 'archived_at')
