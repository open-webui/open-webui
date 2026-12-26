from contextlib import asynccontextmanager

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from open_webui.models import chats as chats_module
from open_webui.models.chats import Chat, Chats


@pytest.fixture
async def async_session(monkeypatch):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as conn:
        await conn.run_sync(Chat.__table__.create)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:

        @asynccontextmanager
        async def _db_context(_db=None):
            yield session

        monkeypatch.setattr(chats_module, 'get_async_db_context', _db_context)
        yield session

    await engine.dispose()


def _make_chat(chat_id: str, user_id: str = 'user-1', folder_id: str | None = 'folder-1') -> Chat:
    return Chat(
        id=chat_id,
        user_id=user_id,
        title=f'Chat {chat_id}',
        chat={'title': f'Chat {chat_id}', 'history': {'messages': {}, 'currentId': None}},
        created_at=1_700_000_000,
        updated_at=1_700_000_000,
        archived=False,
        pinned=False,
        meta={},
        folder_id=folder_id,
    )


@pytest.mark.asyncio
async def test_toggle_archive_preserves_folder_id_across_archive_and_unarchive(async_session: AsyncSession):
    async_session.add(_make_chat('chat-1', folder_id='folder-1'))
    await async_session.commit()

    archived = await Chats.toggle_chat_archive_by_id('chat-1', db=async_session)
    assert archived is not None
    assert archived.archived is True
    assert archived.folder_id == 'folder-1'

    # Archived folder chats remain visible in Archived and All top-level lists, but not Active.
    archived_list = await Chats.get_chat_title_id_list_by_user_id(
        'user-1', status='archived', include_folders=False, db=async_session
    )
    assert [c.id for c in archived_list] == ['chat-1']

    all_list = await Chats.get_chat_title_id_list_by_user_id(
        'user-1', status='all', include_folders=False, db=async_session
    )
    assert [c.id for c in all_list] == ['chat-1']

    active_list = await Chats.get_chat_title_id_list_by_user_id(
        'user-1', status='active', include_folders=False, db=async_session
    )
    assert active_list == []

    # Unarchiving restores the chat back into its original folder.
    unarchived = await Chats.toggle_chat_archive_by_id('chat-1', db=async_session)
    assert unarchived is not None
    assert unarchived.archived is False
    assert unarchived.folder_id == 'folder-1'

    # Now active inside its folder, it is excluded from the folderless top-level active list.
    active_after = await Chats.get_chat_title_id_list_by_user_id(
        'user-1', status='active', include_folders=False, db=async_session
    )
    assert active_after == []


@pytest.mark.asyncio
async def test_folder_delete_without_contents_clears_archived_chat_folder_id(async_session: AsyncSession):
    async_session.add(_make_chat('chat-2', folder_id='folder-2'))
    await async_session.commit()

    archived = await Chats.toggle_chat_archive_by_id('chat-2', db=async_session)
    assert archived is not None and archived.archived is True and archived.folder_id == 'folder-2'

    # Folder deletion with delete_contents=False moves all folder chats (including archived) to root.
    assert await Chats.move_chats_by_folder_id('folder-2', None, db=async_session) is True

    unarchived = await Chats.toggle_chat_archive_by_id('chat-2', db=async_session)
    assert unarchived is not None
    assert unarchived.archived is False
    assert unarchived.folder_id is None


@pytest.mark.asyncio
async def test_archive_all_preserves_existing_behavior(async_session: AsyncSession):
    async_session.add(_make_chat('chat-3', folder_id='folder-3'))
    await async_session.commit()

    assert await Chats.archive_all_chats_by_user_id('user-1', db=async_session) is True

    chat = await async_session.get(Chat, 'chat-3')
    assert chat is not None
    assert chat.archived is True
    assert chat.folder_id is None
