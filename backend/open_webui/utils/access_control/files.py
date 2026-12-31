import logging

from open_webui.env import ENABLE_TOOL_SERVERS, ENABLE_TOOLS, PROFILE_IMAGE_ALLOWED_MIME_TYPES
from open_webui.models.access_grants import AccessGrants
from open_webui.models.artifacts import Artifacts
from open_webui.models.canvases import Canvases
from open_webui.models.channels import Channels
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.chats import Chats
from open_webui.models.config import Config
from open_webui.models.files import Files
from open_webui.models.folders import FolderModel, Folders
from open_webui.models.groups import Groups
from open_webui.models.knowledge import Knowledges
from open_webui.models.models import Models
from open_webui.models.notes import NoteModel, Notes, get_note_files
from open_webui.models.tools import Tools
from open_webui.models.users import UserModel, Users
from open_webui.utils.access_control import has_connection_access
from open_webui.utils.access_control.artifacts import has_artifact_access
from open_webui.utils.access_control.canvases import has_canvas_access
from open_webui.utils.access_control.folders import has_folder_access
from open_webui.utils.access_control.notes import has_note_access
from open_webui.utils.channels import can_use_channels
from open_webui.utils.misc import sanitize_data_for_db
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

FOLDER_FILE_TYPES = {'file', 'collection', 'note'}


def get_note_file_ids(entries: list[dict] | None) -> set[str]:
    if not isinstance(entries, list):
        return set()
    return {
        entry['id']
        for entry in entries
        if isinstance(entry, dict) and entry.get('type') == 'file' and isinstance(entry.get('id'), str) and entry['id']
    }


async def has_access_to_note_files(
    note: NoteModel | None, entries: list[dict] | None, user: UserModel, db: AsyncSession | None = None
) -> bool:
    """Check the editor's read access to newly attached files."""
    if entries is not None and not isinstance(entries, list):
        return False

    # Existing attachments may belong to another editor; only additions need permission.
    added_ids = get_note_file_ids(entries) - get_note_file_ids(get_note_files(note.data) if note else [])
    if not added_ids or user.role == 'admin':
        return True

    group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)}
    for file_id in added_ids:
        if not await has_access_to_file(file_id, 'read', user, db=db, user_group_ids=group_ids):
            return False
    return True


async def has_access_to_file(
    file_id: str | None,
    access_type: str,
    user: UserModel,
    db: AsyncSession | None = None,
    user_group_ids: set[str] | None = None,
) -> bool:
    """
    Check if a user has the specified access to a file through any of:
    - Knowledge bases (ownership or access grants)
    - Shared workspace models that attach the file directly
    - Channels the user is a member of
    - The canvas the file was uploaded to (read only)
    - Shared chats where the file owner owns the chat or attached the file (read only)
    - Shared notes whose owner owns the attached file (read only)
    - Workspace tools that use the file as their icon (read only)
    - Tool server connections that use the file as their icon (read only)

    NOTE: This does NOT check direct file ownership — callers should check
    file.user_id == user.id separately before calling this.
    """
    file_owner_id = (await Files.get_owner_ids_by_file_ids([file_id], db=db)).get(file_id)
    log.debug('Checking if user has %s access to file', access_type)
    if not file_owner_id:
        return False

    # Direct ownership
    if file_owner_id == user.id:
        return True

    # Check if the file is associated with any knowledge bases the user has access to.
    # An object (knowledge base or workspace model) confers write/delete on a file only when
    # the object's OWNER owns that file; otherwise a read-only file laundered into an object
    # the user controls would gain write/delete on it (CWE-863). Knowledge base read is unaffected.
    knowledge_bases = await Knowledges.get_knowledges_by_file_id(file_id, db=db)
    if user_group_ids is None:
        user_group_ids = {
            group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        }
    for knowledge_base in knowledge_bases:
        if (
            knowledge_base.user_id == user.id
            or await AccessGrants.has_access(
                user_id=user.id,
                resource_type='knowledge',
                resource_id=knowledge_base.id,
                permission=access_type,
                user_group_ids=user_group_ids,
                db=db,
            )
        ) and (access_type == 'read' or knowledge_base.user_id == file_owner_id):
            return True

    # Check if the file is associated with any channels the user has access to
    channels = await Channels.get_channels_by_file_id_and_user_id(file_id, user.id, db=db)
    if access_type == 'read' and channels and await can_use_channels(user, db=db):
        return True

    # An image on a canvas is uploaded to it: the file itself says which canvas, as only its owner can set.
    is_profile_image = False
    if access_type == 'read':
        file = await Files.get_file_by_id(file_id, content=False, db=db)
        # A profile image reference must not grant access to other kinds of files.
        # Legacy records can hold a list as content_type.
        content_type = (file.meta or {}).get('content_type') if file else None
        is_profile_image = isinstance(content_type, str) and content_type in PROFILE_IMAGE_ALLOWED_MIME_TYPES
        data = (file.meta or {}).get('data') if file else None
        canvas_id = data.get('canvas_id') if isinstance(data, dict) else None
        canvas = await Canvases.get_canvas_by_id(canvas_id, db=db) if canvas_id else None
        if canvas and await has_canvas_access(user.id, canvas, 'read', db):
            return True

    # Check if the file is associated with any chats the user has access to
    shared_chat_ids = await Chats.get_shared_chat_ids_by_file_id(file_id, owner_id=file_owner_id, db=db)
    if access_type == 'read' and shared_chat_ids:
        accessible_ids = await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='shared_chat',
            resource_ids=shared_chat_ids,
            permission='read',
            user_group_ids=user_group_ids,
            db=db,
        )
        if accessible_ids:
            return True
        for chat_id in shared_chat_ids:
            if await Chats.has_chat_access(chat_id, user, db=db):
                return True

    # Note attachment JSON is user-controlled, so only the file owner's notes can grant access.
    if access_type == 'read':
        note_ids = await Notes.get_note_ids_by_file_id(file_id, owner_id=file_owner_id, db=db)
        if note_ids and await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='note',
            resource_ids=note_ids,
            permission='read',
            user_group_ids=user_group_ids,
            db=db,
        ):
            return True
        for note_id in note_ids:
            note = await Notes.get_note_by_id(note_id, db=db)
            if note and note.folder_id and await has_note_access(user.id, note, 'read', db):
                return True

    # Check if a shared workspace model attaches the file or uses it as an image or avatar.
    # Only models whose owner owns the file count, so revoking access to the file takes effect.
    model_owners = await Models.get_model_owner_ids_by_file_id(
        file_id,
        owner_id=file_owner_id,
        db=db,
        include_background=access_type == 'read',
        include_profile_image=is_profile_image,
    )
    if await AccessGrants.get_accessible_resource_ids(
        user_id=user.id,
        resource_type='model',
        resource_ids=list(model_owners),
        permission=access_type,
        user_group_ids=user_group_ids,
        db=db,
    ):
        return True

    if is_profile_image and ENABLE_TOOLS:
        tool_owners = await Tools.get_tool_owner_ids_by_file_id(file_id, db=db)
        if user.id in tool_owners.values() or await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='tool',
            resource_ids=list(tool_owners),
            permission='read',
            user_group_ids=user_group_ids,
            db=db,
        ):
            return True

    if is_profile_image and ENABLE_TOOL_SERVERS:
        file_content_url = f'/api/v1/files/{file_id}/content'
        for connection in await Config.get('tool_server.connections', [], db=db) or []:
            if (
                (connection.get('config') or {}).get('enable')
                and (connection.get('info') or {}).get('profile_image_url') == file_content_url
                and await has_connection_access(user, connection, user_group_ids)
            ):
                return True

    return False


async def get_accessible_folder_files(
    entries: list[dict] | None,
    user: UserModel,
    db: AsyncSession | None = None,
    user_group_ids: set[str] | None = None,
) -> list[dict]:
    """Filter folder.data['files'] entries to those the caller can read.

    Entries carry a 'type' ('file', 'collection' or 'note') and 'id'. Entries of any other
    shape are dropped because they cannot be access-checked.
    """
    if not isinstance(entries, list):
        return []
    entries = [
        entry
        for entry in entries
        if isinstance(entry, dict) and entry.get('type') in FOLDER_FILE_TYPES and entry.get('id')
    ]
    is_admin = user.role == 'admin'
    if not is_admin and user_group_ids is None:
        user_group_ids = {
            group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        }

    file_owner_ids = await Files.get_owner_ids_by_file_ids(
        [entry.get('id') for entry in entries if entry.get('type') == 'file' and isinstance(entry.get('id'), str)],
        db=db,
    )

    accessible: list[dict] = []
    for entry in entries:
        entry_type = entry.get('type')
        entry_id = entry.get('id')
        if entry_type == 'file':
            is_own_file = isinstance(entry_id, str) and file_owner_ids.get(entry_id) == user.id
            is_existing_file = isinstance(entry_id, str) and entry_id in file_owner_ids
            if (
                is_own_file
                or (is_admin and is_existing_file)
                or await has_access_to_file(entry_id, 'read', user, db=db, user_group_ids=user_group_ids)
            ):
                accessible.append(entry)
        elif entry_type == 'collection':
            if is_admin:
                if await Knowledges.get_knowledge_by_id(entry_id, db=db):
                    accessible.append(entry)
            elif await Knowledges.check_access_by_user_id(
                entry_id, user.id, 'read', db=db, user_group_ids=user_group_ids
            ):
                accessible.append(entry)
        elif entry_type == 'note':
            note = await Notes.get_note_by_id(entry_id, db=db)
            if note and (is_admin or await has_note_access(user.id, note, 'read', db)):
                accessible.append(entry)
    return accessible


async def can_read_all_folder_files(
    entries: list[dict] | None,
    user: UserModel,
    db: AsyncSession | None = None,
) -> bool:
    if entries is None:
        return True
    if not isinstance(entries, list):
        return False
    if not entries:
        return True

    return len(await get_accessible_folder_files(entries, user, db=db)) == len(entries)


async def get_owner_accessible_folder_files(folder: FolderModel, db: AsyncSession | None = None) -> list[dict]:
    """Return the folder entries its owner can still delegate."""
    files = (folder.data or {}).get('files') or []
    if not files:
        return []

    owner = await Users.get_user_by_id(folder.user_id, db=db)
    if not owner:
        return []

    return await get_accessible_folder_files(files, owner, db=db)


def get_chat_file_key(file: dict) -> tuple | None:
    """Key that recognises an unchanged attachment, whatever its name or status. None if it is malformed."""
    key = tuple(file.get(field) for field in ('type', 'id', 'url', 'collection_name')) if isinstance(file, dict) else ()
    return key if key and all(value is None or isinstance(value, str) for value in key) else None


def merge_stored_files(files: list, stored_files: list | None) -> tuple[list, list]:
    """The files with the metadata stored for each, as clients only get it narrowed, and those not stored yet."""
    stored_files = {key: file for file in stored_files or [] if (key := get_chat_file_key(file))}
    merged_files, added_files = [], []
    for file in files:
        stored_file = stored_files.get(get_chat_file_key(file))
        if stored_file:
            file = {**file, **{key: stored_file[key] for key in ('meta', 'file', 'files') if key in stored_file}}
        else:
            added_files.append(file)
        merged_files.append(file)
    return merged_files, added_files


async def has_access_to_chat_file(file: dict, user: UserModel) -> bool:
    """Check read access to what the model gets from an attachment. What no longer exists passes."""
    from open_webui.retrieval.external import is_virtual_knowledge_id
    from open_webui.retrieval.utils import has_access_to_collection, resolve_collection_names
    from open_webui.utils.files import FILE_CONTENT_URL_PATTERN

    item_type, item_id, url, collection_name = get_chat_file_key(file)
    collection_name = (item_id if item_type == 'collection' else collection_name) or ''
    collection_names = resolve_collection_names(collection_name)
    links = [link for link in (item_id, url) if link and not link.startswith('data:')]
    file_ids = [match.group(1) if (match := FILE_CONTENT_URL_PATTERN.match(link)) else link for link in links]
    file_ids += [name.removeprefix('file-') for name in collection_names]
    file_owner_ids = await Files.get_owner_ids_by_file_ids(file_ids)
    entries = [{'type': 'file', 'id': file_id} for file_id, owner_id in file_owner_ids.items() if owner_id != user.id]
    if not await can_read_all_folder_files(entries, user):
        return False

    if item_type == 'chat':
        chat = await Chats.get_chat_metadata_by_id(item_id)
        has_access = not chat or await Chats.has_chat_access(item_id, user, chat=chat)
        return has_access or await AccessGrants.has_access(user.id, 'shared_chat', item_id)
    if user.role == 'admin' or item_type == 'file':
        return True
    if item_type == 'note':
        note = await Notes.get_note_by_id(item_id)
        return not note or await has_note_access(user.id, note)
    if item_type == 'canvas':
        canvas = await Canvases.get_canvas_by_id(item_id)
        return not canvas or await has_canvas_access(user.id, canvas)
    if item_type == 'artifact':
        artifact = await Artifacts.get_artifact_by_id(item_id)
        return not artifact or await has_artifact_access(user.id, artifact)
    if item_type == 'folder':
        folder = await Folders.get_folder_by_id(item_id)
        return not folder or await has_folder_access(user.id, folder, 'read', None)
    if item_type == 'collection' and is_virtual_knowledge_id(item_id):
        return await AccessGrants.has_access(user.id, 'knowledge', item_id)
    for name in collection_names:
        is_reserved = name.startswith(('user-memory-', 'web-search-', 'knowledge-bases'))
        exists = is_reserved or await Knowledges.get_knowledge_by_id(name)
        if exists and not await has_access_to_collection(name, user, 'read'):
            return False
    return True


async def filter_chat_files(chat: dict, user: UserModel, stored_chat: Row | None = None) -> None:
    """Drop attachments the user can't read from a chat and its messages, except those stored there."""
    cleaned_chat = dict(sanitize_data_for_db(chat))
    chat.clear()
    chat.update(cleaned_chat)

    items = [(None, chat), *((chat.get('history') or {}).get('messages') or {}).items()]
    # A legacy list is stored by position.
    items += [(str(message.get('id') or index), message) for index, message in enumerate(chat.get('messages') or [])]
    items = [(message_id, item) for message_id, item in items if item.get('files')]
    stored_items = {None: stored_chat.chat} if stored_chat else {}
    if stored_chat and items:
        message_ids = [message_id for message_id, _ in items if message_id]
        stored_items |= await ChatMessages.get_messages_map_by_message_ids(stored_chat.id, message_ids)

    is_accessible = {}
    for message_id, item in items:
        files, stored_files = item['files'], (stored_items.get(message_id) or {}).get('files')
        stored_keys = {get_chat_file_key(file) for file in stored_files} if isinstance(stored_files, list) else set()
        item['files'] = []
        for file in files if isinstance(files, list) else []:
            key = get_chat_file_key(file)
            if key and key not in stored_keys and key not in is_accessible:
                is_accessible[key] = await has_access_to_chat_file(file, user)
            if key and (key in stored_keys or is_accessible[key]):
                item['files'].append(file)
