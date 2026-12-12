"""add lookup indexes for folders, channel members, shared chats, files and notes

Revision ID: e7a4b9c21d58
Revises: 3b7e1c9a5f20
Create Date: 2026-12-08 00:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = 'e7a4b9c21d58'
down_revision: str | None = '3b7e1c9a5f20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index('ix_folder_user_id', 'folder', ['user_id'], if_not_exists=True)
    op.create_index('ix_folder_parent_id', 'folder', ['parent_id'], if_not_exists=True)
    op.create_index(
        'ix_channel_member_user_id_channel_id', 'channel_member', ['user_id', 'channel_id'], if_not_exists=True
    )
    op.create_index('ix_shared_chat_chat_id', 'shared_chat', ['chat_id'], if_not_exists=True)
    op.create_index('ix_file_user_id_updated_at', 'file', ['user_id', 'updated_at'], if_not_exists=True)
    op.create_index('ix_note_user_id_updated_at', 'note', ['user_id', 'updated_at'], if_not_exists=True)


def downgrade() -> None:
    op.drop_index('ix_note_user_id_updated_at', table_name='note', if_exists=True)
    op.drop_index('ix_file_user_id_updated_at', table_name='file', if_exists=True)
    op.drop_index('ix_shared_chat_chat_id', table_name='shared_chat', if_exists=True)
    op.drop_index('ix_channel_member_user_id_channel_id', table_name='channel_member', if_exists=True)
    op.drop_index('ix_folder_parent_id', table_name='folder', if_exists=True)
    op.drop_index('ix_folder_user_id', table_name='folder', if_exists=True)
