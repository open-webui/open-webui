"""Store cluster revisions independently of Redis availability."""

import sqlalchemy as sa
from alembic import op

revision = 'c8bd52a31f07'
down_revision = 'a8c3e5f2d917'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'cluster_revision',
        sa.Column('namespace', sa.Text(), primary_key=True),
        sa.Column('revision', sa.BigInteger(), nullable=False),
        sa.Column('domains', sa.JSON(), nullable=False),
        sa.Column('last_mutation', sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('cluster_revision')
