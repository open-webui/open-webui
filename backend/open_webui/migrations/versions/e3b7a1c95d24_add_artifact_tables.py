"""add artifact tables

Revision ID: e3b7a1c95d24
Revises: c4a9e2f71b36
Create Date: 2026-12-16 00:00:00

An artifact is a page the model builds: data holds its files and the tools it may call, state what the page
saves. Its history has the shape of skill, tool and the other histories. Sharing uses access grants with
resource_type 'artifact'.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e3b7a1c95d24'
down_revision: str | None = 'c4a9e2f71b36'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())

    if 'artifact' not in tables:
        op.create_table(
            'artifact',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('user_id', sa.Text(), nullable=False),
            sa.Column('title', sa.Text(), nullable=False),
            sa.Column('data', sa.JSON(), nullable=False),
            sa.Column('state', sa.JSON(), nullable=True),
            sa.Column('version_id', sa.Text(), nullable=True),
            sa.Column('meta', sa.JSON(), nullable=True),
            sa.Column('folder_id', sa.Text(), nullable=True),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
            sa.Column('updated_at', sa.BigInteger(), nullable=False),
        )
        op.create_index('ix_artifact_user_id', 'artifact', ['user_id'])
        op.create_index('ix_artifact_folder_id', 'artifact', ['folder_id'])

    if 'artifact_history' not in tables:
        op.create_table(
            'artifact_history',
            sa.Column('id', sa.Text(), primary_key=True, nullable=False),
            sa.Column('artifact_id', sa.Text(), nullable=False),
            sa.Column('parent_id', sa.Text(), nullable=True),
            sa.Column('snapshot', sa.JSON(), nullable=False),
            sa.Column('user_id', sa.Text(), nullable=False),
            sa.Column('commit_message', sa.Text(), nullable=True),
            sa.Column('created_at', sa.BigInteger(), nullable=False),
        )
        op.create_index('ix_artifact_history_artifact_id', 'artifact_history', ['artifact_id'])


def downgrade() -> None:
    op.drop_index('ix_artifact_history_artifact_id', table_name='artifact_history')
    op.drop_table('artifact_history')
    op.drop_index('ix_artifact_folder_id', table_name='artifact')
    op.drop_index('ix_artifact_user_id', table_name='artifact')
    op.drop_table('artifact')
