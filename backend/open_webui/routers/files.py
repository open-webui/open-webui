import asyncio
import errno
import hashlib
import logging
import mimetypes
import os
import uuid
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, StreamingResponse
from open_webui.config import (
    BYPASS_ADMIN_ACCESS_CONTROL,
    STORAGE_LOCAL_CACHE,
    STORAGE_PROVIDER,
    THREAD_POOL_SIZE,
    UPLOAD_DIR,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_db_context, get_async_session
from open_webui.models.access_grants import AccessGrants
from open_webui.models.channels import Channels
from open_webui.models.chats import Chats
from open_webui.models.config import Config
from open_webui.models.files import (
    FileForm,
    FileListResponse,
    FileModelResponse,
    Files,
)
from open_webui.models.groups import Groups
from open_webui.models.knowledge import Knowledges
from open_webui.models.users import Users
from open_webui.retrieval.utils import is_full_text
from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
from open_webui.routers.audio import transcribe
from open_webui.routers.knowledge import check_knowledge_upload_limits
from open_webui.routers.retrieval import ProcessFileForm, index_file, process_file
from open_webui.socket.main import emit_to_users
from open_webui.storage.provider import Storage
from open_webui.utils.auth import get_admin_user, get_verified_user, get_verified_user_by_id
from open_webui.utils.channels import can_use_channels
from open_webui.utils.misc import strict_match_mime_type
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()


from open_webui.utils.access_control.files import has_access_to_file
from open_webui.utils.json_codec import JSONCodec

# Leave half of the worker threads free for uploads while knowledge base syncs queue up.
_knowledge_processing_semaphore: asyncio.Semaphore = asyncio.Semaphore(
    max((THREAD_POOL_SIZE if THREAD_POOL_SIZE and THREAD_POOL_SIZE > 0 else min(32, (os.cpu_count() or 1) + 4)) // 2, 1)
)

# Upload File
# What was entrusted here was given in good faith. Let it
# be returned the same way, whole and undiminished.


async def get_max_file_size_bytes() -> int | None:
    try:
        max_size_mb = int(await Config.get('rag.file.max_size') or 0)
    except (TypeError, ValueError):
        return None
    return max_size_mb * 1024 * 1024 if max_size_mb > 0 else None


def _is_text_file(file_path: str, chunk_size: int = 8192) -> bool:
    """Check if a file is likely a text file by reading a chunk and decoding it.

    Tries UTF-8 first, then falls back to Latin-1 (which accepts every byte
    in 0x00–0xFF) so that legacy-encoded files from Windows environments are
    not misclassified as binary.

    This catches files whose extensions are mis-mapped by mimetypes/browsers
    (e.g. TypeScript .ts → video/mp2t) without maintaining an extension whitelist.
    """
    try:
        resolved = Storage.get_file(file_path)
        with open(resolved, 'rb') as f:
            chunk = f.read(chunk_size)
        if not chunk:
            return False
        # Null bytes are a strong indicator of binary content
        if b'\x00' in chunk:
            return False
        try:
            chunk.decode('utf-8')
        except UnicodeDecodeError:
            # Latin-1 always succeeds (every byte is valid), so this
            # effectively just means "the file has no null bytes and is
            # therefore likely text, even if not valid UTF-8".
            chunk.decode('latin-1')
        return True
    except Exception:
        return False


CHARSET_ALIASES = {
    'latin-1': 'windows-1252',
    'cp932': 'shift_jis',
    'cp949': 'euc-kr',
    'macroman': 'macintosh',
    'maccyrillic': 'x-mac-cyrillic',
    'cp874': 'windows-874',
    'iso8859-16': 'iso-8859-16',
    'utf-16-le': 'utf-16le',
    'utf-16-be': 'utf-16be',
}
MAX_CHARSET_DETECT_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_METADATA_CHARS = 16 * 1024
MAX_UPLOAD_METADATA_KEYS = 64


@lru_cache(maxsize=1)
def _text_charset_extensions() -> frozenset[str]:
    from open_webui.retrieval.loaders.main import known_source_ext

    return frozenset(
        {
            *known_source_ext,
            'csv',
            'tsv',
            'txt',
            'md',
            'markdown',
            'rst',
            'xml',
            'htm',
            'html',
            'jsonc',
            'jsonl',
            'json5',
            'ipynb',
        }
    )


@lru_cache(maxsize=256)
def _detect_content_charset(file_path: str, mtime_ns: int, size: int) -> str | None:
    with open(file_path, 'rb') as f:
        head = f.read(8192)
    if b'\x00' in head and not head.startswith((b'\xff\xfe', b'\xfe\xff')):
        return None
    from open_webui.retrieval.loaders.main import Loader

    encoding = Loader.detect_text_encoding(file_path).lower()
    if encoding == 'utf-8':
        return None
    if encoding == 'utf-16':
        return 'utf-16be' if head.startswith(b'\xfe\xff') else 'utf-16le'
    return CHARSET_ALIASES.get(encoding, encoding)


async def _resolve_content_type(file_path: Path, filename: str, content_type: str | None) -> str | None:
    """Append the detected charset to content_type for non-UTF-8 text files."""
    lower_content_type = (content_type or '').lower()
    media_type = lower_content_type.split(';', 1)[0].strip()
    if 'charset=' in lower_content_type or media_type == 'application/pdf':
        return content_type
    if media_type.startswith(('video/', 'audio/')) or (
        media_type.startswith('image/') and media_type != 'image/svg+xml'
    ):
        return content_type

    file_extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    is_text_media = media_type.startswith('text/')

    def read_charset() -> str | None:
        if not is_text_media and file_extension not in _text_charset_extensions():
            return None
        stat = file_path.stat()
        if stat.st_size == 0 or stat.st_size > MAX_CHARSET_DETECT_BYTES:
            return None
        return _detect_content_charset(str(file_path), stat.st_mtime_ns, stat.st_size)

    charset = await asyncio.to_thread(read_charset)
    if not charset:
        return content_type
    base_type = (content_type or mimetypes.guess_type(filename)[0] or 'text/plain').rstrip('; ')
    return f'{base_type}; charset={charset}'


def _cleanup_local_cache(file_path: str) -> None:
    """Remove the local cached copy of a cloud-stored file after processing."""
    if STORAGE_LOCAL_CACHE or STORAGE_PROVIDER == 'local':
        return
    try:
        local_filename = os.path.basename(file_path)
        local_path = os.path.join(UPLOAD_DIR, local_filename)
        if os.path.isfile(local_path):
            os.remove(local_path)
            log.debug('Cleaned up local cache: %s', local_path)
    except OSError as e:
        log.warning(f'Failed to clean up local cache for {file_path}: {e}')


def _matches_configured_mime_type(supported: list[str] | str, content_type: str) -> bool:
    if isinstance(supported, str):
        supported = supported.split(',')
    supported = [item.strip() for item in (supported or []) if item.strip()]
    if not supported:
        return False
    return bool(strict_match_mime_type(supported, content_type))


def _media_supported_for_extraction(
    content_extraction_engine: str | None, supported: list[str] | str | None, content_type: str
) -> bool:
    if supported is None:
        return content_extraction_engine == 'external'
    return bool(content_extraction_engine and _matches_configured_mime_type(supported, content_type))


async def process_uploaded_file(
    request,
    file,
    file_path,
    file_item,
    file_metadata,
    user,
    db: Optional[AsyncSession] = None,
):
    async def _process_handler(db_session):
        try:
            if file_metadata.get('knowledge_id'):
                await check_knowledge_upload_limits(
                    file_metadata['knowledge_id'],
                    1,
                    file_size=(file_item.meta or {}).get('size'),
                    exclude_file_ids=[file_item.id],
                    db=db_session,
                )
            await Files.update_file_data_by_id(file_item.id, {'status': 'processing'}, db=db_session)
            content_type = file.content_type

            # Detect mis-labeled text files (e.g. .ts → video/mp2t)
            if content_type and content_type.startswith(('image/', 'video/')):
                if await asyncio.to_thread(_is_text_file, file_path):
                    content_type = 'text/plain'

            stt_supported = await Config.get('audio.stt.supported_content_types', [])
            content_extraction_engine = await Config.get('rag.content_extraction_engine')
            content_extraction_supported_media_mime_types = await Config.get(
                'rag.content_extraction.supported_media_mime_types'
            )

            if content_type and strict_match_mime_type(stt_supported, content_type):
                # Audio / STT-supported files → transcribe then index
                file_path_processed = await asyncio.to_thread(Storage.get_file, file_path)
                result = await transcribe(
                    request,
                    file_path_processed,
                    file_metadata,
                    user,
                )
                await index_file(
                    request,
                    ProcessFileForm(file_id=file_item.id, content=result.get('text', '')),
                    user=user,
                    db=db_session,
                )

            elif (
                content_type
                and content_type.startswith(('image/', 'video/'))
                and not _media_supported_for_extraction(
                    content_extraction_engine, content_extraction_supported_media_mime_types, content_type
                )
            ):
                if content_type.startswith('video/'):
                    # Keep videos for multimodal processing; text extraction can time out detecting their encoding.
                    log.info('Video file detected (%s), skipping text extraction', content_type)
                else:
                    raise Exception(f'File type {content_type} is not supported for processing')

            else:
                # Documents, or media files explicitly enabled for the
                # configured content extraction engine.
                if not content_type:
                    log.info('File type %s is not provided, but trying to process anyway', file.content_type)
                await index_file(
                    request,
                    ProcessFileForm(file_id=file_item.id),
                    user=user,
                    db=db_session,
                )

            # Auto-link to Knowledge Collection when uploaded from one (#24807).
            # Mirrors POST /knowledge/{id}/file/add so linking doesn't depend
            # on the frontend staying connected after upload.
            knowledge_id = file_metadata.get('knowledge_id')
            if knowledge_id:
                try:
                    # Gate like POST /knowledge/{id}/file/add: a client-supplied
                    # metadata.knowledge_id must not let a non-writer attach files (CWE-862/863).
                    knowledge = await Knowledges.get_knowledge_by_id(id=knowledge_id, db=db_session)
                    can_write = bool(knowledge) and (
                        knowledge.user_id == user.id
                        or user.role == 'admin'
                        or await AccessGrants.has_access(
                            user_id=user.id,
                            resource_type='knowledge',
                            resource_id=knowledge.id,
                            permission='write',
                            db=db_session,
                        )
                    )
                    if not can_write:
                        log.warning(
                            f'Refusing to auto-link file {file_item.id} to knowledge '
                            f'{knowledge_id}: user {user.id} lacks write access'
                        )
                    else:
                        directory_id = file_metadata.get('directory_id') or None
                        if directory_id:
                            directory = await Knowledges.get_directory_by_id(directory_id, db=db_session)
                            if not directory or directory.knowledge_id != knowledge_id:
                                log.warning(
                                    'Ignoring directory %s: not a directory of knowledge %s', directory_id, knowledge_id
                                )
                                directory_id = None

                        knowledge_file = await Knowledges.add_file_to_knowledge_by_id(
                            knowledge_id=knowledge_id,
                            file_id=file_item.id,
                            user_id=user.id,
                            directory_id=directory_id,
                            db=db_session,
                        )
                        if not knowledge_file:
                            raise Exception(f'Failed to link file {file_item.id} to knowledge {knowledge_id}')
                        try:
                            await index_file(
                                request,
                                ProcessFileForm(file_id=file_item.id, collection_name=knowledge_id),
                                user=user,
                                db=db_session,
                            )
                        except Exception:
                            await Knowledges.remove_file_from_knowledge_by_id(knowledge_id, file_item.id, db=db_session)
                            raise
                        log.info('Linked file %s to knowledge %s', file_item.id, knowledge_id)
                except Exception as e:
                    log.warning(f'Failed to link file {file_item.id} to knowledge {knowledge_id}: {e}')
                    raise

            # Completion includes the durable knowledge link, when requested.
            await Files.update_file_data_by_id(file_item.id, {'status': 'completed', 'error': None}, db=db_session)
            await emit_to_users('file:status', {'file_id': file_item.id, 'status': 'completed'}, [user.id])

        except Exception as e:
            log.error(f'Error processing file: {file_item.id}')
            error = str(e.detail) if hasattr(e, 'detail') else str(e)
            await Files.update_file_data_by_id(
                file_item.id,
                {
                    'status': 'failed',
                    'error': error,
                },
                db=db_session,
            )
            await emit_to_users('file:status', {'file_id': file_item.id, 'status': 'failed', 'error': error}, [user.id])

    try:
        if db:
            await _process_handler(db)
        else:
            async with get_async_db_context() as db_session:
                await _process_handler(db_session)
    finally:
        _cleanup_local_cache(file_path)


@router.post('/', response_model=FileModelResponse)
async def upload_file(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    metadata: Optional[dict | str] = Form(None),
    process: bool = Query(True),
    process_in_background: bool = Query(True),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    result = await upload_file_handler(
        request,
        file=file,
        metadata=metadata,
        process=process,
        process_in_background=process_in_background,
        user=user,
        background_tasks=background_tasks,
        db=db,
    )

    if isinstance(result, dict):
        result_id = result.get('id')
        result_filename = result.get('filename')
        result_meta = result.get('meta') or {}
    else:
        result_id = result.id
        result_filename = result.filename
        result_meta = result.meta or {}

    result_content_type = (
        result_meta.get('content_type') if isinstance(result_meta, dict) else getattr(result_meta, 'content_type', None)
    )
    await publish_event(
        request,
        EVENTS.FILE_UPLOADED,
        actor=user,
        subject_id=result_id,
        data={'filename': result_filename, 'content_type': result_content_type},
    )
    return result


async def upload_file_handler(
    request: Request,
    file: UploadFile = File(...),
    metadata: Optional[dict | str] = Form(None),
    process: bool = Query(True),
    process_in_background: bool = Query(True),
    user=Depends(get_verified_user),
    background_tasks: Optional[BackgroundTasks] = None,
    db: Optional[AsyncSession] = None,
):
    log.debug('file.content_type: %s %s', file.content_type, process)

    if isinstance(metadata, str):
        if len(metadata) > MAX_UPLOAD_METADATA_CHARS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Metadata is too large'),
            )
        try:
            metadata = JSONCodec.loads(metadata)
        except JSONCodec.JSONDecodeError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Invalid metadata format'),
            )
        if isinstance(metadata, dict) and len(metadata) > MAX_UPLOAD_METADATA_KEYS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Metadata is too large'),
            )
    file_metadata = metadata if metadata else {}

    try:
        unsanitized_filename = file.filename
        filename = os.path.basename(unsanitized_filename)

        file_extension = os.path.splitext(filename)[1]
        # Remove the leading dot from the file extension and lowercase it
        file_extension = file_extension[1:].lower() if file_extension else ''

        allowed_file_extensions = await Config.get('rag.file.allowed_extensions')
        if process and allowed_file_extensions:
            allowed_file_extensions = [ext for ext in allowed_file_extensions if ext]

            if file_extension not in allowed_file_extensions:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT(f'File type {file_extension} is not allowed'),
                )

        file_size = file.size
        if file_size is None:

            def _read_size() -> int:
                file.file.seek(0, os.SEEK_END)
                size = file.file.tell()
                file.file.seek(0)
                return size

            file_size = await asyncio.to_thread(_read_size)

        knowledge_id = file_metadata.get('knowledge_id')
        if knowledge_id:
            knowledge = await Knowledges.get_knowledge_by_id(knowledge_id, db=db)
            if not knowledge or not (
                knowledge.user_id == user.id
                or user.role == 'admin'
                or await AccessGrants.has_access(
                    user_id=user.id, resource_type='knowledge', resource_id=knowledge_id, permission='write', db=db
                )
            ):
                raise HTTPException(403, ERROR_MESSAGES.ACCESS_PROHIBITED)
            await check_knowledge_upload_limits(knowledge_id, 1, batch=True, file_size=file_size, db=db)

        max_bytes = await get_max_file_size_bytes()
        if max_bytes is not None and file_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=ERROR_MESSAGES.FILE_TOO_LARGE(size=f'{max_bytes // (1024 * 1024)} MB'),
            )

        # Prefer readable storage names for admins, but fall back if the filesystem rejects it.
        id = str(uuid.uuid4())
        name = filename
        filename = f'{id}_{filename}'
        tags = {
            'OpenWebUI-User-Email': user.email,
            'OpenWebUI-User-Id': user.id,
            'OpenWebUI-User-Name': user.name,
            'OpenWebUI-File-Id': id,
        }
        try:
            file_size, file_path = await asyncio.to_thread(Storage.upload_file, file.file, filename, tags)
        except OSError as e:
            if e.errno != errno.ENAMETOOLONG:
                log.exception(e)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT(e.strerror or 'Error uploading file'),
                )

            file.file.seek(0)
            filename = f'{id}.{file_extension}' if file_extension else id
            try:
                file_size, file_path = await asyncio.to_thread(Storage.upload_file, file.file, filename, tags)
            except OSError as e:
                log.exception(e)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT(e.strerror or 'Error uploading file'),
                )

        if knowledge_id:
            try:
                await check_knowledge_upload_limits(knowledge_id, 0, file_size=file_size, db=db)
            except HTTPException:
                await asyncio.to_thread(Storage.delete_file, file_path)
                raise

        # SHA-256 of raw uploaded bytes for incremental sync diffing.
        # If the client pre-computed and sent file_hash, use that.
        def _compute_hash() -> str:
            file.file.seek(0)
            digest = hashlib.sha256()
            while chunk := file.file.read(64 * 1024):
                digest.update(chunk)
            return digest.hexdigest()

        file_hash = file_metadata.get('file_hash') or await asyncio.to_thread(_compute_hash)

        file_item = await Files.insert_new_file(
            user.id,
            FileForm(
                **{
                    'id': id,
                    'filename': name,
                    'path': file_path,
                    'data': {
                        **({'status': 'pending'} if process else {}),
                    },
                    'meta': {
                        'name': name,
                        'content_type': (file.content_type if isinstance(file.content_type, str) else None),
                        'size': file_size,
                        'file_hash': file_hash,
                        'data': file_metadata,
                    },
                }
            ),
            db=db,
        )

        if 'channel_id' in file_metadata:
            channel = await Channels.get_channel_by_id_and_user_id(file_metadata['channel_id'], user.id, db=db)
            if channel and await can_use_channels(user, db=db):
                await Channels.add_file_to_channel_by_id(channel.id, file_item.id, user.id, db=db)

        if process:
            if background_tasks and process_in_background:

                async def _background_handler():
                    async with _knowledge_processing_semaphore if knowledge_id else nullcontext():
                        await process_uploaded_file(
                            request,
                            file,
                            file_path,
                            file_item,
                            file_metadata,
                            user,
                        )

                background_tasks.add_task(_background_handler)
                return {'status': True, **file_item.model_dump()}
            else:
                await process_uploaded_file(
                    request,
                    file,
                    file_path,
                    file_item,
                    file_metadata,
                    user,
                    db=db,
                )
                file_item = await Files.get_file_by_id(file_item.id) or file_item
                return {'status': True, **file_item.model_dump()}
        else:
            if file_item:
                return file_item
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT('Error uploading file'),
                )

    except HTTPException as e:
        raise e
    except Exception as e:
        log.exception(e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                ERROR_MESSAGES.EMPTY_CONTENT
                if isinstance(e, ValueError) and e.args == (ERROR_MESSAGES.EMPTY_CONTENT,)
                else ERROR_MESSAGES.DEFAULT('Error uploading file')
            ),
        )


# List Files


PAGE_SIZE = 50


@router.get('/', response_model=FileListResponse)
async def list_files(
    user=Depends(get_verified_user),
    page: int = Query(1, ge=1, description='Page number (1-indexed)'),
    content: bool = Query(True),
    db: AsyncSession = Depends(get_async_session),
):
    skip = (page - 1) * PAGE_SIZE
    user_id = None if (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL) else user.id

    return await Files.get_file_list(user_id=user_id, skip=skip, limit=PAGE_SIZE, content=content, db=db)


# Search Files


async def _search_files(filename: str, content: bool, skip: int, limit: int, user_id: str | None, db: AsyncSession):
    return await Files.search_files(user_id=user_id, filename=filename, skip=skip, limit=limit, content=content, db=db)


@router.get('/search', response_model=list[FileModelResponse])
async def search_files(
    filename: str = Query(
        ...,
        description="Filename pattern to search for. Supports wildcards such as '*.txt'",
    ),
    content: bool = Query(True),
    skip: int = Query(0, ge=0, description='Number of files to skip'),
    limit: int = Query(100, ge=1, le=1000, description='Maximum number of files to return'),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    user_id = None if (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL) else user.id
    files = await _search_files(filename, content, skip, limit, user_id, db)
    if not files:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail='No files found matching the pattern.',
        )
    return files


@router.get('/user/search', response_model=list[FileModelResponse])
async def search_user_files(
    filename: str = Query('*'),
    content: bool = Query(False),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=1000),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    return await _search_files(filename, content, skip, limit, user.id, db)


# Count Files


@router.get('/count', response_model=int)
async def count_files(
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    user_id = None if (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL) else user.id
    return await Files.count_files_by_user_id(user_id=user_id, db=db)


@router.get('/user/count', response_model=int)
async def count_user_files(
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    return await Files.count_files_by_user_id(user_id=user.id, db=db)


# Delete All Files


@router.delete('/all')
async def delete_all_files(
    request: Request, user=Depends(get_admin_user), db: AsyncSession = Depends(get_async_session)
):
    result = await Files.delete_all_files(db=db)
    if result:
        try:
            await asyncio.to_thread(Storage.delete_all_files)
            await ASYNC_VECTOR_DB_CLIENT.reset()
        except Exception as e:
            log.exception(e)
            log.error('Error deleting files')
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error deleting files'),
            )
        await publish_event(request, EVENTS.FILE_ALL_DELETED, actor=user, subject_type='file')
        return {'message': 'All files deleted successfully'}
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ERROR_MESSAGES.DEFAULT('Error deleting files'),
        )


# Get File By Id


@router.get('/{id}', response_model=Optional[dict])
async def get_file_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    file = await Files.get_file_by_id(id, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'read', user, db=db):
        config = await Config.get_many(
            'rag.full_context_char_threshold', 'rag.full_text_threshold_type', 'rag.tiktoken_encoding_name', db=db
        )
        content = (file.data or {}).get('content') or ''
        full_text = await asyncio.to_thread(is_full_text, content, config)
        return {**file.model_dump(), 'full_text': full_text}
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


@router.get('/{id}/process/status')
async def get_file_process_status(
    id: str,
    stream: bool = Query(False),
    user=Depends(get_verified_user),
):
    # Let DB helpers own short-lived sessions so remote calls and streams do not hold pool connections.
    file_owner_ids = await Files.get_owner_ids_by_file_ids([id])

    if id not in file_owner_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file_owner_ids[id] == user.id or user.role == 'admin' or await has_access_to_file(id, 'read', user):
        if stream:
            MAX_FILE_PROCESSING_DURATION = 3600 * 2

            async def event_stream(file_id):
                for _ in range(MAX_FILE_PROCESSING_DURATION):
                    file_status = await Files.get_file_status_by_id(file_id)
                    if file_status:
                        status = file_status['status']

                        if status:
                            event = {'status': status}
                            if status == 'failed':
                                event['error'] = file_status['error']

                            yield f'data: {JSONCodec.dumps(event)}\n\n'
                            if status in ('completed', 'failed'):
                                break
                        else:
                            # Legacy
                            break
                    else:
                        yield f'data: {JSONCodec.dumps({"status": "not_found"})}\n\n'
                        break

                    await asyncio.sleep(1)

                    # Access can be revoked while the stream is open.
                    refreshed_user = await get_verified_user_by_id(user.id)
                    if not refreshed_user or not (
                        file_owner_ids[file_id] == refreshed_user.id
                        or refreshed_user.role == 'admin'
                        or await has_access_to_file(file_id, 'read', refreshed_user)
                    ):
                        yield f'data: {JSONCodec.dumps({"status": "not_found"})}\n\n'
                        break

            return StreamingResponse(
                event_stream(id),
                media_type='text/event-stream',
            )
        else:
            file_status = await Files.get_file_status_by_id(id)
            if not file_status:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=ERROR_MESSAGES.NOT_FOUND,
                )
            return {'status': file_status['status'] or 'pending', 'error': file_status['error']}
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Get File Data Content By Id


@router.get('/{id}/data/content')
async def get_file_data_content_by_id(
    id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    file = await Files.get_file_by_id(id, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'read', user, db=db):
        return {'content': file.data.get('content', '')}
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Update File Data Content By Id


class ContentForm(BaseModel):
    content: str


@router.post('/{id}/data/content/update')
async def update_file_data_content_by_id(
    request: Request,
    id: str,
    form_data: ContentForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    file = await Files.get_file_by_id(id, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'write', user, db=db):
        if not form_data.content.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.EMPTY_CONTENT)

        max_size = await Config.get('rag.file.max_size')
        if max_size and len(form_data.content.encode('utf-8')) > int(max_size) * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=ERROR_MESSAGES.FILE_TOO_LARGE(size=f'{max_size} MB'),
            )
        try:
            await process_file(
                request,
                ProcessFileForm(file_id=id, content=form_data.content),
                user=user,
                db=db,
            )
            file = await Files.get_file_by_id(id=id, db=db)
        except Exception as e:
            if isinstance(e, HTTPException) and e.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
                raise
            log.exception(e)
            log.error(f'Error processing file: {id}')
            raise HTTPException(
                status_code=500, detail='Failed to process indexed text. Your changes were not fully indexed.'
            ) from e

        # Propagate content change to all knowledge collections referencing
        # this file.  Without this the old embeddings remain in the knowledge
        # collection and RAG returns both stale and current data (#20558).
        knowledges = await Knowledges.get_knowledges_by_file_id(id, db=db)
        failed_collections = []
        for knowledge in knowledges:
            try:
                old_vectors = await ASYNC_VECTOR_DB_CLIENT.query(collection_name=knowledge.id, filter={'file_id': id})
                old_vector_ids = old_vectors.ids[0] if old_vectors and old_vectors.ids else []

                # Re-add from the now-updated file-{file_id} collection before
                # removing old vectors, so a failed reindex keeps the KB usable.
                await process_file(
                    request,
                    ProcessFileForm(file_id=id, collection_name=knowledge.id),
                    user=user,
                    db=db,
                )
                if old_vector_ids:
                    await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=knowledge.id, ids=old_vector_ids)
            except Exception as e:
                log.warning(f'Failed to update knowledge {knowledge.id} after content change for file {id}: {e}')
                failed_collections.append(knowledge.id)

        await publish_event(
            request,
            EVENTS.FILE_CONTENT_UPDATED,
            actor=user,
            subject_id=id,
            data={'content_preview': form_data.content[:300]},
        )
        if failed_collections:
            raise HTTPException(
                status_code=500,
                detail='Indexed text was saved, but some knowledge collections could not be reindexed. Retry saving to complete indexing.',
            )
        return {'content': file.data.get('content', '')}
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Get File Content By Id


@router.get('/{id}/content')
async def get_file_content_by_id(
    id: str,
    user=Depends(get_verified_user),
    attachment: bool = Query(False),
    db: AsyncSession = Depends(get_async_session),
):
    file = await Files.get_file_by_id(id, content=False, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'read', user, db=db):
        try:
            if not file.path:
                raise HTTPException(status_code=404, detail='Original file is unavailable.')
            file_path = await asyncio.to_thread(Storage.get_file, file.path)
            file_path = Path(file_path)

            # Check if the file already exists in the cache
            if file_path.is_file():
                # Handle Unicode filenames
                filename = file.meta.get('name', file.filename)
                encoded_filename = quote(filename)  # RFC5987 encoding

                content_type = file.meta.get('content_type')
                filename = file.meta.get('name', file.filename)
                encoded_filename = quote(filename)
                headers = {}

                if attachment:
                    headers['Content-Disposition'] = f"attachment; filename*=UTF-8''{encoded_filename}"
                else:
                    if content_type == 'application/pdf' or filename.lower().endswith('.pdf'):
                        headers['Content-Disposition'] = f"inline; filename*=UTF-8''{encoded_filename}"
                        content_type = 'application/pdf'
                    elif content_type != 'text/plain':
                        headers['Content-Disposition'] = f"attachment; filename*=UTF-8''{encoded_filename}"
                    content_type = await _resolve_content_type(file_path, filename, content_type)

                return FileResponse(file_path, headers=headers, media_type=content_type)

            else:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=ERROR_MESSAGES.NOT_FOUND,
                )
        except HTTPException as e:
            raise e
        except Exception as e:
            log.exception(e)
            log.error('Error getting file content')
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error getting file content'),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


@router.get('/{id}/content/html')
async def get_html_file_content_by_id(
    id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    file = await Files.get_file_by_id(id, content=False, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    file_user = await Users.get_user_by_id(file.user_id, db=db)
    if not file_user or file_user.role != 'admin':
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'read', user, db=db):
        try:
            file_path = await asyncio.to_thread(Storage.get_file, file.path)
            file_path = Path(file_path)

            # Check if the file already exists in the cache
            if file_path.is_file():
                log.debug('file_path: %s', file_path)
                return FileResponse(file_path)
            else:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=ERROR_MESSAGES.NOT_FOUND,
                )
        except HTTPException as e:
            raise e
        except Exception as e:
            log.exception(e)
            log.error('Error getting file content')
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error getting file content'),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


@router.get('/{id}/content/{file_name}')
async def get_file_content_by_id(
    id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    file = await Files.get_file_by_id(id, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'read', user, db=db):
        file_path = file.path

        # Handle Unicode filenames
        filename = file.meta.get('name', file.filename)
        encoded_filename = quote(filename)  # RFC5987 encoding
        headers = {'Content-Disposition': f"attachment; filename*=UTF-8''{encoded_filename}"}

        if file_path:
            file_path = await asyncio.to_thread(Storage.get_file, file_path)
            file_path = Path(file_path)

            # Check if the file already exists in the cache
            if file_path.is_file():
                return FileResponse(file_path, headers=headers, media_type=file.meta.get('content_type') or None)

        # Legacy records can retain a path after their original upload has disappeared.
        # Preserve their indexed text as the download fallback.
        if not file_path or not file_path.is_file():
            # File path doesn’t exist, return the content as .txt if possible
            file_content = file.data.get('content', '')
            file_name = file.filename

            # Create a generator that encodes the file content
            def generator():
                yield file_content.encode('utf-8')

            return StreamingResponse(
                generator(),
                media_type='text/plain',
                headers=headers,
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Rename File By Id


class FileRenameForm(BaseModel):
    filename: str


@router.post('/{id}/rename')
async def rename_file_by_id(
    request: Request,
    id: str,
    form_data: FileRenameForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    file = await Files.get_file_by_id(id, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'write', user, db=db):
        result = await Files.update_file_name_by_id(id, form_data.filename, db=db)
        if result:
            await publish_event(
                request,
                EVENTS.FILE_RENAMED,
                actor=user,
                subject_id=id,
                data={'filename': form_data.filename},
            )
            return result
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error renaming file'),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Delete File By Id


@router.delete('/{id}')
async def delete_file_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    file = await Files.get_file_by_id(id, db=db)

    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if file.user_id == user.id or user.role == 'admin' or await has_access_to_file(id, 'write', user, db=db):
        # Clean up KB associations and embeddings before deleting
        knowledges = await Knowledges.get_knowledges_by_file_id(id, db=db)
        for knowledge in knowledges:
            # Remove KB-file relationship
            await Knowledges.remove_file_from_knowledge_by_id(knowledge.id, id, db=db)
            # Clean KB embeddings (same logic as /knowledge/{id}/file/remove)
            try:
                await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=knowledge.id, filter={'file_id': id})
            except Exception as e:
                log.debug('KB embedding cleanup for %s: %s', knowledge.id, e)

        result = await Files.delete_file_by_id(id, db=db)
        if result:
            try:
                await asyncio.to_thread(Storage.delete_file, file.path)
                file_collection = f'file-{id}'
                if await ASYNC_VECTOR_DB_CLIENT.has_collection(collection_name=file_collection):
                    await ASYNC_VECTOR_DB_CLIENT.delete_collection(collection_name=file_collection)
            except Exception as e:
                log.exception(e)
                log.error('Error deleting files')
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT('Error deleting files'),
                )
            await publish_event(
                request,
                EVENTS.FILE_DELETED,
                actor=user,
                subject_id=id,
                data={'filename': file.filename},
            )
            return {'message': 'File deleted successfully'}
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error deleting file'),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )
