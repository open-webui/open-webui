"""Artifacts: pages the model builds. Their files, the pages' own address, what they save and the tools they call."""

import asyncio
import base64
import hashlib
import io
import logging
import mimetypes
import os
import posixpath
import re
import time
import uuid
import zipfile
from itertools import pairwise
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse
from open_webui.config import IFRAME_CSP, UPLOAD_DIR
from open_webui.models.artifact_history import ArtifactHistories
from open_webui.models.artifacts import ArtifactModel, ArtifactResponse, Artifacts, get_artifact_snapshot
from open_webui.models.auth_sessions import session_deadline
from open_webui.models.auths import Auths
from open_webui.models.config import Config
from open_webui.models.files import Files
from open_webui.models.users import UserModel, Users
from open_webui.storage.provider import Storage
from open_webui.utils.access_control import has_permission
from open_webui.utils.access_control.artifacts import has_artifact_access
from open_webui.utils.access_control.files import has_access_to_file
from open_webui.utils.auth import create_token, decode_token, is_api_key_active, is_verified_user
from open_webui.utils.chat_id import CHANNEL_CHAT_ID_PREFIX
from open_webui.utils.files import FILE_CONTENT_URL_PATTERN
from open_webui.utils.machines import get_machine_archive
from open_webui.utils.skill_files import MAX_FILES, MAX_IMPORT_BYTES, validate_path
from PIL import Image
from pydantic import BaseModel, ConfigDict, ValidationError

log = logging.getLogger(__name__)

PAGE_SCRIPT = (Path(__file__).parent / 'artifact_page.js').read_text(encoding='utf-8')
PREVIEW_MAX_BYTES = 4 * 1024 * 1024
PREVIEW_MAX_PIXELS = 1_000_000

# What the platform's own table may lack or get wrong; a browser refuses scripts and modules with another type.
CONTENT_TYPES = {
    '.js': 'text/javascript',
    '.mjs': 'text/javascript',
    '.css': 'text/css',
    '.html': 'text/html',
    '.htm': 'text/html',
    '.json': 'application/json',
    '.svg': 'image/svg+xml',
    '.wasm': 'application/wasm',
    '.webp': 'image/webp',
    '.woff2': 'font/woff2',
}


# Built-in tools that only read the user's own data, so a page they allowed may call them without asking again.
# Not search_web or fetch_url: their arguments leave the server, so a page could send out what it read.
READ_ONLY_BUILTINS = {
    'get_current_timestamp',
    'search_tasks',
    'list_calendars',
    'search_calendar_events',
    'list_automations',
    'search_notes',
    'search_chats',
    'view_chat',
    'search_channels',
    'search_channel_messages',
    'view_channel_message',
}


class ArtifactOperationError(ValueError):
    pass


class ArtifactOperation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    op: Literal['put', 'edit', 'delete']
    path: str = ''
    content: str | None = None
    encoding: Literal['base64'] | None = None
    source: str | None = None
    old_text: str | None = None
    new_text: str | None = None


# Access


async def can_use_artifacts(user) -> bool:
    config = await Config.get_many('artifacts.enable', 'user.permissions')
    if not config.get('artifacts.enable'):
        return False
    return user.role == 'admin' or await has_permission(user.id, 'features.artifacts', config.get('user.permissions'))


def artifact_response(artifact: ArtifactModel, write_access: bool) -> ArtifactResponse:
    data = {
        'files': [
            {key: file[key] for key in ('path', 'size', 'content_type', 'hash')} for file in artifact.data['files']
        ],
        'tools': [tool_summary(tool) for tool in artifact.data['tools']],
    }
    return ArtifactResponse(
        **{**artifact.model_dump(exclude={'state'}), 'data': data},
        write_access=write_access,
    )


def tool_summary(tool: dict) -> dict:
    read_only = tool['read_only'] or (tool['source']['type'] == 'builtin' and tool['name'] in READ_ONLY_BUILTINS)
    return {'name': f'{tool["namespace"]}.{tool["name"]}', 'read_only': read_only}


# Files
#
# An artifact's file list names stored contents. Versions share contents that did not change, so contents are only
# deleted once no version lists them.


_download_lock = asyncio.Lock()


async def get_local_path(file: dict) -> str:
    """The file on this server. Contents never change, so a copy already here is used as it is."""
    local = os.path.join(UPLOAD_DIR, re.split(r'[\\/]', file['storage_path'])[-1])

    def is_here():
        return os.path.isfile(local) and os.path.getsize(local) == file['size']

    if await asyncio.to_thread(is_here):
        return local
    async with _download_lock:
        if await asyncio.to_thread(is_here):
            return local
        return await asyncio.to_thread(Storage.get_file, file['storage_path'])


async def read_file(file: dict) -> bytes:
    if not file['size']:
        return b''
    return await asyncio.to_thread(Path(await get_local_path(file)).read_bytes)


async def delete_contents(storage_paths) -> set[str]:
    deleted = set()
    for storage_path in storage_paths:
        try:
            await asyncio.to_thread(Storage.delete_file, storage_path)
            deleted.add(storage_path)
        except Exception as e:
            log.warning('Could not delete %s: %s', storage_path, e)
    return deleted


def storage_paths_of(snapshots: list[dict]) -> set[str]:
    return {
        file['storage_path'] for snapshot in snapshots for file in snapshot['data']['files'] if file['storage_path']
    }


async def read_source(request, user, metadata: dict, source: str) -> dict[str, bytes] | bytes:
    """A file's contents, or a machine folder's files by their path in it."""
    if match := FILE_CONTENT_URL_PATTERN.match(source):
        file = await Files.get_file_by_id(match.group(1))
        if not file or not (
            file.user_id == user.id or user.role == 'admin' or await has_access_to_file(file.id, 'read', user)
        ):
            raise ArtifactOperationError(f'{source} was not found')
        return await asyncio.to_thread(lambda: Path(Storage.get_file(file.path)).read_bytes())

    archive = await get_machine_archive(request, user, metadata, source, max_bytes=MAX_IMPORT_BYTES)

    def extract():
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            entries = [entry for entry in zipped.infolist() if not entry.is_dir()]
            # The sizes in the archive, not the archive's own, are what has to fit.
            if len(entries) > MAX_FILES:
                raise ArtifactOperationError(f'{source} has more than {MAX_FILES} files')
            if sum(entry.file_size for entry in entries) > MAX_IMPORT_BYTES:
                raise ArtifactOperationError(f'{source} exceeds {MAX_IMPORT_BYTES // 1024 // 1024} MiB')
            return {entry.filename.replace('\\', '/'): zipped.read(entry) for entry in entries}

    files = await asyncio.to_thread(extract)
    # A folder's entries start with its name; a single file's is the name alone.
    if len(files) == 1 and '/' not in (name := next(iter(files))):
        return files[name]
    return {name.split('/', 1)[1]: data for name, data in files.items()}


async def apply_operations(artifact_id: str, files: list[dict], operations: list, request, user, metadata: dict):
    """The file list after the operations, and what was stored for it. Nothing stays stored if one fails."""
    if len(operations) > 2 * MAX_FILES:
        raise ArtifactOperationError(f'One request may contain at most {2 * MAX_FILES} operations')
    limit = await Config.get('rag.file.max_size')
    result = {file['path']: file for file in files}
    contents = {file['hash']: file['storage_path'] for file in files}
    stored = []
    failed_deletes: set[str] = set()

    async def put(path: str, data: bytes):
        try:
            validate_path(path)
        except ValueError as e:
            raise ArtifactOperationError(f'{e}: {path}') from None
        if limit and len(data) > int(limit) * 1024 * 1024:
            raise ArtifactOperationError(f'{path} exceeds {limit} MB')
        digest = hashlib.sha256(data).hexdigest()
        # Local storage refuses empty files, and they need none.
        if digest not in contents:
            storage_path = None
            if data:
                _, storage_path = await asyncio.to_thread(
                    Storage.upload_file, io.BytesIO(data), f'artifact_{artifact_id}_{uuid.uuid4()}', {}
                )
                stored.append(storage_path)
            contents[digest] = storage_path
        extension = posixpath.splitext(path)[1].lower()
        result[path] = {
            'path': path,
            'size': len(data),
            'content_type': CONTENT_TYPES.get(extension)
            or mimetypes.guess_type(path)[0]
            or 'application/octet-stream',
            'hash': digest,
            'storage_path': contents[digest],
        }

    def under(path: str) -> list[str]:
        folder = path + '/'
        return [name for name in result if not path or name == path or name.startswith(folder)]

    try:
        for index, raw in enumerate(operations):
            used = {file['storage_path'] for file in result.values()}
            if unused := [
                storage_path
                for storage_path in stored
                if storage_path not in used and storage_path not in failed_deletes
            ]:
                deleted = await delete_contents(unused)
                unused_set = set(unused)
                failed_deletes.update(unused_set - deleted)
                stored[:] = [storage_path for storage_path in stored if storage_path not in deleted]
                for digest, storage_path in list(contents.items()):
                    if storage_path in unused_set:
                        del contents[digest]
            try:
                operation = ArtifactOperation.model_validate(raw)
                path = operation.path.removeprefix('./').strip('/')
                path = '' if path == '.' else path
                if operation.op == 'put':
                    if (operation.content is None) == (operation.source is None):
                        raise ArtifactOperationError('put takes either content or source')
                    if operation.source is not None:
                        data = await read_source(request, user, metadata, operation.source)
                        if isinstance(data, dict):
                            # Builds name their files by content, so the old build's files go when the new one comes.
                            for name in under(path):
                                del result[name]
                            for name, content in data.items():
                                await put(f'{path}/{name}' if path else name, content)
                            continue
                        await put(path or posixpath.basename(operation.source), data)
                    elif operation.encoding == 'base64':
                        await put(path, base64.b64decode(operation.content, validate=True))
                    else:
                        await put(path, operation.content.encode('utf-8'))
                elif operation.op == 'edit':
                    if path not in result:
                        raise ArtifactOperationError(f'{path} was not found')
                    if not operation.old_text or operation.new_text is None:
                        raise ArtifactOperationError('edit takes old_text and new_text')
                    text = (await read_file(result[path])).decode('utf-8')
                    count = text.count(operation.old_text)
                    if count != 1:
                        raise ArtifactOperationError(
                            f'old_text must occur exactly once in {path}; it occurs {count} times'
                        )
                    await put(path, text.replace(operation.old_text, operation.new_text).encode('utf-8'))
                else:
                    matched = under(path) if path else []
                    if not matched:
                        raise ArtifactOperationError(f'{path or "The path"} was not found')
                    for name in matched:
                        del result[name]
            except (ValueError, ValidationError) as e:
                reason = (
                    '; '.join(
                        f'{field}: {error["msg"]}' if (field := '.'.join(map(str, error['loc']))) else error['msg']
                        for error in e.errors(include_input=False)
                    )
                    if isinstance(e, ValidationError)
                    else str(e)
                )
                raise ArtifactOperationError(f'Operation {index}: {reason}') from e

        if 'index.html' not in result:
            raise ArtifactOperationError('An artifact needs an index.html')
        if len(result) > MAX_FILES:
            raise ArtifactOperationError(f'An artifact may contain at most {MAX_FILES} files')
        for parent, path in pairwise(sorted(name + '/' for name in result)):
            if path.startswith(parent):
                raise ArtifactOperationError(f'A file is also used as a folder: {path[:-1]}')
    except BaseException:
        await delete_contents(stored)
        raise
    used = {file['storage_path'] for file in result.values()}
    await delete_contents([storage_path for storage_path in stored if storage_path not in used])
    return sorted(result.values(), key=lambda file: file['path']), [path for path in stored if path in used]


# Tools


async def tool_params(request, user) -> dict:
    from open_webui.utils.oauth import get_system_oauth_token

    return {
        '__user__': user.model_dump(),
        '__request__': request,
        '__metadata__': {},
        '__event_emitter__': None,
        '__event_call__': None,
        '__oauth_token__': await get_system_oauth_token(request, user),
    }


async def resolve_tools(request, user, names: list[str], saved: list[dict]) -> list[dict]:
    """The tools a page may call, as "connector.tool" names. New ones have to be ones this user can use."""
    from open_webui.utils.automations import get_automation_builtins
    from open_webui.utils.tools import find_tool

    known = {f'{tool["namespace"]}.{tool["name"]}': tool for tool in saved}
    extra_params = await tool_params(request, user)
    builtins = None
    tools = []
    for name in dict.fromkeys(names):
        if name in known:
            tools.append(known[name])
            continue
        if name.startswith('machine.'):
            raise ArtifactOperationError(f'A page has no machine, so it cannot call "{name}"')
        if name.startswith('builtin.') and builtins is None:
            builtins = await get_automation_builtins(request, extra_params)
        try:
            tool, definition = await find_tool(request, user, name, extra_params, builtins or {})
        except HTTPException as e:
            raise ArtifactOperationError(f'"{name}" cannot be used: {e.detail}') from e
        if not tool:
            raise ArtifactOperationError(f'No tool "{name}" you can use')
        annotations = (definition or {}).get('annotations') or {}
        tools.append({**tool, 'read_only': annotations.get('readOnlyHint') is True})
    return tools


async def call_artifact_tool(request, user, artifact: ArtifactModel, name: str, arguments: dict):
    """Call one of the artifact's tools as this user. The app asked them first where that is needed."""
    from open_webui.utils.automations import get_automation_builtins
    from open_webui.utils.tools import call_tool_source

    tool = next((tool for tool in artifact.data['tools'] if f'{tool["namespace"]}.{tool["name"]}' == name), None)
    if not tool:
        raise HTTPException(403, f'This artifact may not call "{name}".')
    if not await is_approved(user, artifact.id, artifact.data):
        raise HTTPException(409, 'This artifact changed. Open it again.')
    extra_params = await tool_params(request, user)
    builtins = await get_automation_builtins(request, extra_params) if tool['source']['type'] == 'builtin' else {}
    return await call_tool_source(request, user, tool['source'], arguments, extra_params, builtins)


async def is_approved(user: UserModel, artifact_id: str, data: dict) -> bool:
    """Whether the page is the one this person allowed. A new title alone changes nothing."""
    ui_settings = (user.settings.ui if user.settings else None) or {}
    version_id = (ui_settings.get('artifactTools') or {}).get(artifact_id)
    # Older approvals are lists of tool names.
    if not isinstance(version_id, str):
        return False
    entry = await ArtifactHistories.get_history_by_id(artifact_id, version_id)
    return entry is not None and entry.snapshot['data'] == data


# Changes


async def emit_to_artifact(artifact_id: str, type: str, data: dict) -> None:
    from open_webui.socket.main import sio

    await sio.emit(
        'events', {'data': {'type': type, 'data': {'id': artifact_id, **data}}}, room=f'artifact:{artifact_id}'
    )


async def create_artifact(
    request,
    user,
    title: str,
    operations: list,
    tools: list[str] | None = None,
    metadata: dict | None = None,
    **options,
) -> ArtifactModel:
    id = str(uuid.uuid4())
    sources = await resolve_tools(request, user, tools or [], [])
    files, stored = await apply_operations(id, [], operations, request, user, metadata or {})
    try:
        return await Artifacts.insert_new_artifact(id, user.id, title, {'files': files, 'tools': sources}, **options)
    except BaseException:
        await delete_contents(stored)
        raise


async def update_artifact(
    request,
    user,
    artifact: ArtifactModel,
    expected_version_id: str | None = None,
    title: str | None = None,
    operations: list | None = None,
    tools: list[str] | None = None,
    commit_message: str | None = None,
    metadata: dict | None = None,
) -> ArtifactModel:
    data, stored = dict(artifact.data), []
    if tools is not None:
        data['tools'] = await resolve_tools(request, user, tools, artifact.data['tools'])
    if operations:
        data['files'], stored = await apply_operations(
            artifact.id, artifact.data['files'], operations, request, user, metadata or {}
        )
    try:
        updated = await Artifacts.update_artifact_by_id(
            artifact.id,
            # The files were built on the version read here, so nothing newer may be replaced by them.
            expected_version_id or artifact.version_id,
            user.id,
            title=title,
            data=data,
            commit_message=commit_message,
        )
        if not updated:
            raise HTTPException(404, 'Artifact not found')
    except BaseException:
        await delete_contents(stored)
        raise
    if updated.version_id != artifact.version_id:
        chat_id = metadata.get('chat_id') if metadata else None
        is_own_change = metadata is None or (
            chat_id and not chat_id.startswith(CHANNEL_CHAT_ID_PREFIX) and not metadata.get('automation_id')
        )
        has_new_tools = any(tool not in artifact.data['tools'] for tool in updated.data['tools'])
        if is_own_change and not has_new_tools and await is_approved(user, artifact.id, artifact.data):
            approvals = {**user.settings.ui['artifactTools'], artifact.id: updated.version_id}
            await Users.update_user_settings_by_id(user.id, {'ui': {'artifactTools': approvals}})
        await emit_to_artifact(artifact.id, 'artifact:updated', {'version_id': updated.version_id})
    return updated


async def set_artifact_version(artifact: ArtifactModel, version_id: str, expected_version_id: str) -> ArtifactModel:
    updated = await Artifacts.update_artifact_version(artifact.id, version_id, expected_version_id)
    if not updated:
        raise HTTPException(404, 'Artifact not found')
    await emit_to_artifact(artifact.id, 'artifact:updated', {'version_id': updated.version_id})
    return updated


async def set_artifact_state(artifact_id: str, changes: dict, client_id: str | None = None) -> dict:
    """Save values by key and tell open pages. `client_id` is the page that sent them, which has them already."""
    state = await Artifacts.update_artifact_state_by_id(artifact_id, changes)
    if state is None:
        raise HTTPException(404, 'Artifact not found')
    await emit_to_artifact(artifact_id, 'artifact:state:updated', {'changes': changes, 'client_id': client_id})
    return state


async def delete_artifact_version(artifact: ArtifactModel, version_id: str) -> bool:
    entry = await ArtifactHistories.get_history_by_id(artifact.id, version_id)
    if not entry:
        return False
    paths = storage_paths_of([entry.snapshot])
    if not await ArtifactHistories.delete_history_entry(artifact.id, version_id):
        return False
    if paths:
        still_used = await ArtifactHistories.get_storage_paths_by_artifact_id(artifact.id, candidates=paths)
        await delete_contents(paths - still_used)
    return True


async def delete_artifact(artifact: ArtifactModel) -> None:
    from open_webui.socket.main import sio

    storage_paths = await ArtifactHistories.get_storage_paths_by_artifact_id(artifact.id)
    if preview := (artifact.meta or {}).get('preview'):
        storage_paths.add(preview['storage_path'])
    await Artifacts.delete_artifact_by_id(artifact.id)
    await delete_contents(storage_paths)
    await emit_to_artifact(artifact.id, 'artifact:deleted', {})
    await sio.close_room(f'artifact:{artifact.id}')


# The picture in the list
#
# The page draws it (artifact_page.js) when someone who can edit opens a version that has none. Everyone who can open
# the artifact sees it, so the app never takes one after a page got a connector's result (ArtifactFrame.svelte).


async def set_artifact_preview(artifact: ArtifactModel, version_id: str, data: bytes) -> bool:
    def encode() -> bytes:
        # Encoding it again makes sure that what is served is a picture.
        with Image.open(io.BytesIO(data), formats=('PNG',)) as image:
            if image.width * image.height > PREVIEW_MAX_PIXELS:
                raise ValueError('Preview image must be at most 1 megapixel.')
            output = io.BytesIO()
            image.convert('RGB').save(output, 'PNG', optimize=True)
            return output.getvalue()

    try:
        encoded = await asyncio.to_thread(encode)
    except Exception as e:
        raise HTTPException(400, 'Not an image') from e
    size, storage_path = await asyncio.to_thread(
        Storage.upload_file, io.BytesIO(encoded), f'artifact_{artifact.id}_{uuid.uuid4()}', {}
    )
    try:
        saved, previous = await Artifacts.update_artifact_preview_by_id(
            artifact.id, {'version_id': version_id, 'size': size, 'storage_path': storage_path}
        )
    except BaseException:
        await delete_contents([storage_path])
        raise
    # Either the picture before this one, or this one if the page changed meanwhile.
    unused = previous if saved else {'storage_path': storage_path}
    if unused:
        await delete_contents([unused['storage_path']])
    return saved


async def get_artifact_preview(artifact: ArtifactModel) -> Response:
    preview = (artifact.meta or {}).get('preview')
    if not preview:
        raise HTTPException(404, 'Not found')
    return FileResponse(
        await get_local_path(preview),
        media_type='image/png',
        headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'},
    )


# The page
#
# A page runs in a sandboxed frame with no origin of its own, so its requests carry no sign-in: the token in its
# address is what lets it read its files, and it opens nothing else.

ORIGIN = re.compile(r'https?://(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?')
SANDBOX = 'allow-scripts allow-forms allow-modals'
OPEN_SANDBOX = f'{SANDBOX} allow-downloads allow-popups'


async def create_artifact_view(
    request: Request, user, artifact: ArtifactModel, version_id: str | None, origin: str
) -> dict:
    """The address of a page's files, for this user in this session."""
    if not ORIGIN.fullmatch(origin):
        raise HTTPException(400, 'Invalid origin')
    snapshot = await get_artifact_snapshot(artifact, version_id)
    auth = await Auths.get_auth_by_id(user.id)
    if auth is None:
        raise HTTPException(401, 'Invalid token')
    token = create_token(
        {
            'typ': 'artifact_view',
            'artifact': artifact.id,
            'version': version_id or artifact.version_id,
            'user': user.id,
            'session_stamp': auth.session_stamp,
            'sid': getattr(request.state, 'claims', {}).get('sid'),
            'api_key_hash': getattr(request.state, 'api_key_hash', None),
            # The page's policy names its own address, which only the browser knows for sure behind a proxy.
            'origin': origin,
        }
    )
    closed = bool(snapshot['data']['tools'])
    payload, signature = token.rsplit('.', 1)
    return {
        'path': f'/api/v1/artifacts/view/{signature}/{payload}/',
        'closed': closed,
        'tools': [tool_summary(tool) for tool in snapshot['data']['tools']],
        'version_id': version_id or artifact.version_id,
        'approved': await is_approved(user, artifact.id, snapshot['data']),
    }


def closed_page_csp(base: str) -> str:
    """A page that can read someone's connectors reaches its own files and nothing else.

    It can still navigate itself, which only the frame around it can refuse (ArtifactFrame.svelte).
    """
    return '; '.join(
        [
            f'sandbox {SANDBOX}',
            "default-src 'none'",
            f"script-src 'unsafe-inline' 'unsafe-eval' blob: {base}",
            f"style-src 'unsafe-inline' {base}",
            f'img-src data: blob: {base}',
            f'media-src data: blob: {base}',
            f'font-src data: {base}',
            f'connect-src data: blob: {base}',
            'worker-src blob:',
            "base-uri 'none'",
            "form-action 'none'",
        ]
    )


def add_page_script(html: str) -> str:
    script = f'<script>{PAGE_SCRIPT}</script>'
    # Before anything of the page's own, but after the doctype, which has to come first.
    for tag in (r'<head\b[^<>]*>', r'<html\b[^<>]*>', r'<!doctype\b[^<>]*>'):
        if match := re.search(tag, html, re.I):
            return html[: match.end()] + script + html[match.end() :]
    return script + html


async def get_artifact_page(token: str, path: str) -> Response:
    data = decode_token(token)
    if not data or data.get('typ') != 'artifact_view':
        raise HTTPException(401, 'This page has expired')
    auth, user, session = await Auths.get_auth_user_session(data['user'], data.get('sid'))
    if auth is None or not is_verified_user(user) or data['session_stamp'] != auth.session_stamp:
        raise HTTPException(401, 'This page has expired')
    if data.get('sid') and (not session or session_deadline(session) <= time.time()):
        raise HTTPException(401, 'This page has expired')
    if not data.get('sid') and data['iat'] + 3600 <= time.time():
        raise HTTPException(401, 'This page has expired')
    if data.get('api_key_hash') and not await is_api_key_active(user, data['api_key_hash']):
        raise HTTPException(401, 'This page has expired')
    artifact = await Artifacts.get_artifact_by_id(data['artifact'])
    if (
        not artifact
        or not await can_use_artifacts(user)
        or (user.role != 'admin' and not await has_artifact_access(user.id, artifact, 'read'))
    ):
        raise HTTPException(404, 'Not found')

    snapshot = await get_artifact_snapshot(artifact, data['version'])
    files = {file['path']: file for file in snapshot['data']['files']}
    file = files.get(path) or files.get(f'{path.rstrip("/")}/index.html'.lstrip('/'))
    if not file:
        raise HTTPException(404, 'Not found')

    if snapshot['data']['tools']:
        signature = token.rsplit('.', 1)[1]
        csp = closed_page_csp(f'{data["origin"]}/api/v1/artifacts/view/{signature}/')
    else:
        csp = '; '.join(filter(None, [f'sandbox {OPEN_SANDBOX}', IFRAME_CSP]))
    headers = {
        'Content-Security-Policy': csp,
        # The page has no origin, so to the browser even its own files are another site's.
        'Access-Control-Allow-Origin': '*',
        'Cross-Origin-Resource-Policy': 'cross-origin',
        'Referrer-Policy': 'no-referrer',
        'X-Content-Type-Options': 'nosniff',
        'Cache-Control': 'private, no-store',
    }
    if file['content_type'] == 'text/html':
        html = add_page_script((await read_file(file)).decode('utf-8', errors='replace'))
        return Response(html, media_type='text/html', headers=headers)
    if not file['size']:
        return Response(b'', media_type=file['content_type'], headers=headers)
    return FileResponse(await get_local_path(file), media_type=file['content_type'], headers=headers)
