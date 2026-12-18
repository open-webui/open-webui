"""add saml_assertion table

Revision ID: b3f7c21d9e58
Revises: 7d2f4b9c1e60
Create Date: 2026-12-17 22:30:00

Which assertion IDs SAML sign-in has used.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b3f7c21d9e58'
down_revision: str | None = '7d2f4b9c1e60'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if 'saml_assertion' not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            'saml_assertion',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('expires_at', sa.BigInteger(), nullable=False),
        )
        op.create_index('ix_saml_assertion_expires', 'saml_assertion', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_saml_assertion_expires', table_name='saml_assertion')
    op.drop_table('saml_assertion')
