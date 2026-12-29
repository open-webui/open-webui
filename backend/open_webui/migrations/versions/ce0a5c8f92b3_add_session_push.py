"""Keep mobile push registrations for the lifetime of a native session."""

from alembic import op
import sqlalchemy as sa

revision = 'ce0a5c8f92b3'
down_revision = 'a8c3e5f2d917'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('auth_session', sa.Column('expo_push_token', sa.Text(), nullable=True))
    op.add_column('auth_session', sa.Column('push_registration_id', sa.Text(), nullable=True))
    op.create_index('idx_auth_session_expo_push_token', 'auth_session', ['expo_push_token'], unique=True)


def downgrade():
    op.drop_index('idx_auth_session_expo_push_token', table_name='auth_session')
    op.drop_column('auth_session', 'push_registration_id')
    op.drop_column('auth_session', 'expo_push_token')
