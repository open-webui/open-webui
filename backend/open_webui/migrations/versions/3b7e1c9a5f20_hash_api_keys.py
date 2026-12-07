"""hash api keys

Revision ID: 3b7e1c9a5f20
Revises: 8c91f49f5dfb
Create Date: 2026-12-07 00:00:00

Store a SHA-256 digest of each API key instead of the key. Not reversible.
"""

import hashlib
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = '3b7e1c9a5f20'
down_revision: str | None = '8c91f49f5dfb'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


api_key = sa.table(
    'api_key',
    sa.column('id', sa.Text()),
    sa.column('key', sa.Text()),
    sa.column('data', sa.JSON()),
)


def upgrade() -> None:
    if context.is_offline_mode():
        return

    conn = op.get_bind()
    rows = conn.execute(
        sa.select(api_key.c.id, api_key.c.key, api_key.c.data).where(api_key.c.key.like('sk-%'))
    ).fetchall()

    for key_id, key, data in rows:
        conn.execute(
            sa.update(api_key)
            .where(api_key.c.id == key_id)
            .values(
                key=hashlib.sha256(key.encode()).hexdigest(),
                data={**(data or {}), 'hint': f'{key[:3]}…{key[-4:]}'},
            )
        )


def downgrade() -> None:
    pass
