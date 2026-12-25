"""
Built-in tools for Open WebUI.

These tools are automatically available when native function calling is enabled.

IMPORTANT: DO NOT IMPORT THIS MODULE DIRECTLY IN OTHER PARTS OF THE CODEBASE.
"""

import asyncio
import base64
import logging
import mimetypes
import ntpath
import time
from collections.abc import Callable
from typing import Any, Literal, Optional, Union
from urllib.parse import quote, unquote

from fastapi import HTTPException, Request
from sqlalchemy import and_

from open_webui.models.automations import AutomationSchedule
from open_webui.utils.machines import is_machine_ref, machine_id_of, strip_machine_prefix
from open_webui.env import (
    KNOWLEDGE_GREP_MAX_MATCHES,
    VIEW_FILE_DEFAULT_MAX_CHARS,
    VIEW_FILE_MAX_CHARS,
)
from open_webui.events import EVENTS, publish_event
from open_webui.models.channels import Channel, ChannelMember, Channels
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.chats import Chat, Chats, chat_search_content_query, chat_search_terms
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.messages import Message, Messages
from open_webui.models.notes import (
    NotePageConflict,
    Notes,
    get_content_files,
    get_content_links,
    get_page,
    matching_page,
)
from open_webui.models.users import UserModel, Users, UserSettings
from open_webui.retrieval.utils import filter_source_metadata, get_app_reranking_function, get_content_from_url
from open_webui.routers.images import (
    CreateImageForm,
    EditImageForm,
    get_image_data_url,
    image_edits,
    image_generations,
)
from open_webui.routers.videos import CreateVideoForm, video_generations
from open_webui.utils.images.connections import get_requested_image_model
from open_webui.utils.videos.connections import get_requested_video_model
from open_webui.routers.memories import (
    ListMemoryPathsForm,
    ReadMemoryPathForm,
    SearchMemoriesForm,
    UpdateMemoriesForm,
    apply_memory_updates,
    get_request_chat_memories,
)
from open_webui.routers.memories import (
    list_memory_paths as _list_memory_paths,
)
from open_webui.routers.memories import (
    read_memory_path as _read_memory_path,
)
from open_webui.routers.memories import (
    search_memories as _search_memories,
)
from open_webui.routers.retrieval import search_web as _search_web
from open_webui.socket.main import close_changed_note_documents, refresh_access, sio
from open_webui.tools.visualizations import render_visualization  # noqa: F401 — re-exported
from open_webui.tools.knowledge_fs import kb_exec  # noqa: F401 — re-exported
from open_webui.utils.access_control.files import has_access_to_note_files
from open_webui.utils.access_control.folders import has_folder_write_access
from open_webui.utils.access_control.notes import has_note_access
from open_webui.utils.chat_id import is_saved_chat_id, is_temporary_chat_id
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.memory import get_chat_search_condition
from open_webui.utils.misc import limit_search_terms
from open_webui.utils.notifications import notify_target
from open_webui.utils.sanitize import sanitize_code
from open_webui.utils.skill_files import SkillFile, SkillFileOperation, skill_content_page, skill_overview
from open_webui.utils.machines import get_machine_file, upload_files_to_machine

log = logging.getLogger(__name__)

MAX_KNOWLEDGE_BASE_SEARCH_ITEMS = 10_000


async def _emit_note_updated(request: Request, user: dict, note) -> None:
    await sio.emit('events', {'data': {'type': 'note:updated', 'data': note.model_dump()}}, to=f'note:{note.id}')
    await publish_event(
        request,
        EVENTS.NOTE_UPDATED,
        actor=user,
        subject_id=note.id,
        data={'title': note.title},
    )


async def _has_read_access_to_file(
    file,
    user: dict,
    model_knowledge: Optional[list[dict]] = None,
) -> bool:
    """Check if a user can read a file via ownership, admin role, model attachment, or access grants."""
    user_id = user.get('id')
    user_role = user.get('role', 'user')
    if file.user_id == user_id or user_role == 'admin':
        return True
    if model_knowledge and any(item.get('type') == 'file' and item.get('id') == file.id for item in model_knowledge):
        return True
    from open_webui.utils.access_control.files import has_access_to_file

    return await has_access_to_file(
        file_id=file.id,
        access_type='read',
        user=UserModel(**user),
    )


# Time utilities


async def notify(
    message: str,
    target: str = '',
    title: str = '',
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Send a notification to the user's configured notification target.

    :param message: Notification body.
    :param target: Optional target id or name. Empty uses the default target.
    :param title: Optional notification title.
    """
    user_id = (__user__ or {}).get('id')
    if not user_id:
        return 'Notification failed: user not found.'

    app_name = getattr(getattr(__request__, 'app', None), 'state', None)
    # LICENSE covers this Open WebUI notification identifier.
    # Do not alter, remove, obscure, or replace it except as LICENSE permits:
    # https://docs.openwebui.com/license.
    app_name = getattr(app_name, 'WEBUI_NAME', 'Open WebUI')
    try:
        result = await notify_target(user_id, message, target=target, title=title, app_name=app_name)
        return f'Notification sent to {result.get("target_id")}.'
    except Exception as e:
        return f'Notification failed: {e}'


async def get_current_timestamp(
    days_ago: int = 0,
    weeks_ago: int = 0,
    months_ago: int = 0,
    years_ago: int = 0,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Get the current Unix timestamp, optionally adjusted by days, weeks, months, or years.
    Use it to calculate timestamps for date filtering in search functions.
    Examples: "last week" = weeks_ago=1, "3 days ago" = days_ago=3, "a year ago" = years_ago=1

    :param days_ago: Number of days to subtract from current time (default: 0)
    :param weeks_ago: Number of weeks to subtract from current time (default: 0)
    :param months_ago: Number of months to subtract from current time (default: 0)
    :param years_ago: Number of years to subtract from current time (default: 0)
    :return: JSON with current_timestamp and calculated_timestamp (both in seconds)
    """
    try:
        import datetime

        from dateutil.relativedelta import relativedelta

        now = datetime.datetime.now(datetime.timezone.utc)
        current_ts = int(now.timestamp())

        # Calculate the adjusted time
        total_days = days_ago + (weeks_ago * 7)
        adjusted = now - datetime.timedelta(days=total_days)

        # Months and years need calendar arithmetic; February refuses to be 30 days.
        if months_ago > 0 or years_ago > 0:
            adjusted = adjusted - relativedelta(months=months_ago, years=years_ago)

        adjusted_ts = int(adjusted.timestamp())

        result = {
            'current_timestamp': current_ts,
            'current_iso': now.isoformat(),
            'calculated_timestamp': adjusted_ts,
            'calculated_iso': adjusted.isoformat(),
        }

        # Include the user's local time if timezone is available
        tz_name = __user__.get('timezone') if __user__ else None
        if tz_name:
            try:
                from zoneinfo import ZoneInfo

                user_tz = ZoneInfo(tz_name)
                result['user_local_iso'] = now.astimezone(user_tz).isoformat()
                result['calculated_local_iso'] = adjusted.astimezone(user_tz).isoformat()
                result['user_timezone'] = tz_name
            except Exception:
                pass

        return JSONCodec.dumps(result, ensure_ascii=False)
    except ImportError:
        # Fallback without dateutil
        import datetime

        now = datetime.datetime.now(datetime.timezone.utc)
        current_ts = int(now.timestamp())
        total_days = days_ago + (weeks_ago * 7) + (months_ago * 30) + (years_ago * 365)
        adjusted = now - datetime.timedelta(days=total_days)
        adjusted_ts = int(adjusted.timestamp())
        result = {
            'current_timestamp': current_ts,
            'current_iso': now.isoformat(),
            'calculated_timestamp': adjusted_ts,
            'calculated_iso': adjusted.isoformat(),
        }

        tz_name = __user__.get('timezone') if __user__ else None
        if tz_name:
            try:
                from zoneinfo import ZoneInfo

                user_tz = ZoneInfo(tz_name)
                result['user_local_iso'] = now.astimezone(user_tz).isoformat()
                result['calculated_local_iso'] = adjusted.astimezone(user_tz).isoformat()
                result['user_timezone'] = tz_name
            except Exception:
                pass

        return JSONCodec.dumps(result, ensure_ascii=False)
    except Exception as e:
        log.exception(f'get_current_timestamp error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Web search tools


async def search_web(
    query: str,
    count: Optional[int] = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search the public web for information. Best for current events, external references,
    or topics not covered in internal documents.

    :param query: The search query to look up
    :param count: Number of results to return (default: admin-configured value)
    :return: JSON with search results containing title, link, and snippet for each result
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        engine = await Config.get('web.search.engine')
        user = UserModel(**__user__) if __user__ else None

        configured = await Config.get('web.search.result_count')
        max_count = 5 if configured is None else configured
        count = max(1, min(count, max_count)) if count is not None else max_count

        results = await _search_web(__request__, engine, query, user)

        # Limit results
        results = results[:count] if results else []

        return JSONCodec.dumps(
            [{'title': r.title, 'link': r.link, 'snippet': r.snippet} for r in results],
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'search_web error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def fetch_url(
    url: str,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Fetch and extract the main text content from a web page URL.

    :param url: The URL to fetch content from
    :return: The extracted text content from the page
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        content, _ = await get_content_from_url(__request__, url)

        # Truncate if configured (WEB_FETCH_MAX_CONTENT_LENGTH)
        # Guard: content may be None if the web loader silently failed
        if content is not None:
            max_length = await Config.get('web.fetch.max_content_length')
            if max_length and max_length > 0 and len(content) > max_length:
                content = content[:max_length] + '\n\n[Content truncated...]'
        else:
            content = ''

        return content
    except Exception as e:
        log.warning(f'fetch_url error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Image generation tools


async def generate_image(
    prompt: str,
    size: Optional[str] = None,
    image_urls: Optional[list[str]] = None,
    __request__: Request = None,
    __user__: dict = None,
    __event_emitter__: callable = None,
    __chat_id__: str = None,
    __message_id__: str = None,
    __metadata__: dict = None,
    __event_call__: callable = None,
) -> str:
    """
    Generate an image from a text prompt, or transform existing images when image_urls is given.
    Edits include adding, removing, replacing, inpainting, extending, or compositing image content.

    :param prompt: A detailed description of the image to generate, or of the change to make to the given images
    :param size: Optional output size in WIDTHxHEIGHT pixels (e.g. "1536x1024"), supported by the configured image model.
        Omit to use the configured default.
    :param image_urls: Source image URLs or absolute file paths to modify or use as composition inputs (optional)
    :return: Image URLs and, when a terminal is selected, machine_path for display_file or further processing.
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None
        model = get_requested_image_model(__metadata__)
        metadata = (
            {'channel_id': __chat_id__.removeprefix('channel:'), 'message_id': __message_id__}
            if isinstance(__chat_id__, str) and __chat_id__.startswith('channel:')
            else None
        )

        if image_urls:
            if not await Config.get('images.edit.enable'):
                return JSONCodec.dumps({'error': 'Image editing is disabled'})
            resolved_images = []
            for url in image_urls:
                if (url.startswith('/') or ntpath.isabs(url)) and not url.startswith('/api/v1/files/'):
                    data = await get_machine_file(
                        __request__, user, __metadata__ or {}, url, max_bytes=50 * 1024 * 1024
                    )
                    url = await asyncio.to_thread(get_image_data_url, data)
                resolved_images.append(url)
            images = await image_edits(
                request=__request__,
                form_data=EditImageForm(prompt=prompt, image=resolved_images, size=size, model=model),
                metadata=metadata,
                user=user,
            )
        else:
            if not await Config.get('image_generation.enable'):
                return JSONCodec.dumps({'error': 'Image generation is disabled'})
            images = await image_generations(
                request=__request__,
                form_data=CreateImageForm(prompt=prompt, size=size, model=model),
                metadata=metadata,
                user=user,
            )

        await upload_files_to_machine(__request__, user, images, __metadata__ or {}, {'__event_call__': __event_call__})

        # Prepare file entries for the images
        image_files = [{'type': 'image', **img} for img in images]

        # Persist files to DB if chat context is available
        if is_saved_chat_id(__chat_id__) and __message_id__ and images:
            db_files = await Chats.add_message_files_by_id_and_message_id(
                __chat_id__,
                __message_id__,
                image_files,
            )
            if db_files is not None:
                image_files = db_files

        # Emit the images to the UI if event emitter is available
        if __event_emitter__ and image_files:
            await __event_emitter__(
                {
                    'type': 'chat:message:files',
                    'data': {
                        'files': image_files,
                    },
                }
            )
            # Return a message indicating the image is already displayed
            return JSONCodec.dumps(
                {
                    'status': 'success',
                    'message': (
                        'The image is already visible in chat. Use machine_path with machine tools or '
                        'display_file when available to continue the requested task.'
                    ),
                    'images': images,
                },
                ensure_ascii=False,
            )

        return JSONCodec.dumps({'status': 'success', 'images': images}, ensure_ascii=False)
    except Exception as e:
        log.exception(f'generate_image error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Video generation tools


async def generate_video(
    prompt: str,
    seconds: Optional[int] = None,
    size: Optional[str] = None,
    image_urls: Optional[list[str]] = None,
    video_urls: Optional[list[str]] = None,
    audio_urls: Optional[list[str]] = None,
    __request__: Request = None,
    __user__: dict = None,
    __event_emitter__: callable = None,
    __chat_id__: str = None,
    __message_id__: str = None,
    __metadata__: dict = None,
    __event_call__: callable = None,
) -> str:
    """
    Generate a video based on a text prompt, optionally from reference images, videos and audio.

    :param prompt: A detailed description of the video to generate
    :param seconds: Optional length in seconds (e.g. 8), supported by the configured video model.
        Omit to use the configured default.
    :param size: Optional output size in WIDTHxHEIGHT pixels (e.g. "1280x720"), supported by the configured video model.
        Omit to use the configured default.
    :param image_urls: Optional images to start the video from or to use as references (e.g. a character and
        a background), as URLs from the conversation or terminal paths. Most models use only the first.
    :param video_urls: Optional reference videos, as URLs from the conversation or terminal paths.
        Only reference-to-video models use them.
    :param audio_urls: Optional reference audio (e.g. a character's voice), as URLs from the conversation or
        terminal paths. Only reference-to-video models use them.
    :return: Video URLs and, when a terminal is selected, machine_path for display_file or further processing.
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None

        async def resolve(urls: list[str] | None, image: bool = False) -> list[str]:
            """Terminal paths become data URLs; other URLs pass through."""
            resolved = []
            for url in urls or []:
                if (url.startswith('/') or ntpath.isabs(url)) and not url.startswith('/api/v1/files/'):
                    data = await get_machine_file(
                        __request__, user, __metadata__ or {}, url, max_bytes=50 * 1024 * 1024
                    )
                    if image:
                        url = await asyncio.to_thread(get_image_data_url, data)
                    else:
                        mime_type = mimetypes.guess_type(url)[0] or 'application/octet-stream'
                        url = f'data:{mime_type};base64,{base64.b64encode(data).decode()}'
                resolved.append(url)
            return resolved

        videos = await video_generations(
            request=__request__,
            form_data=CreateVideoForm(
                prompt=prompt,
                seconds=seconds,
                size=size,
                image=await resolve(image_urls, image=True),
                video=await resolve(video_urls),
                audio=await resolve(audio_urls),
                model=get_requested_video_model(__metadata__),
            ),
            metadata=(
                {'channel_id': __chat_id__.removeprefix('channel:'), 'message_id': __message_id__}
                if isinstance(__chat_id__, str) and __chat_id__.startswith('channel:')
                else None
            ),
            user=user,
        )

        await upload_files_to_machine(__request__, user, videos, __metadata__ or {}, {'__event_call__': __event_call__})

        # Prepare file entries for the videos
        video_files = [{'type': 'video', **video} for video in videos]

        # Persist files to DB if chat context is available
        if is_saved_chat_id(__chat_id__) and __message_id__ and videos:
            db_files = await Chats.add_message_files_by_id_and_message_id(
                __chat_id__,
                __message_id__,
                video_files,
            )
            if db_files is not None:
                video_files = db_files

        # Emit the videos to the UI if event emitter is available
        if __event_emitter__ and video_files:
            await __event_emitter__(
                {
                    'type': 'chat:message:files',
                    'data': {
                        'files': video_files,
                    },
                }
            )
            # Return a message indicating the video is already displayed
            return JSONCodec.dumps(
                {
                    'status': 'success',
                    'message': (
                        'The video is already visible in chat. Use machine_path with machine tools or '
                        'display_file when available to continue the requested task.'
                    ),
                    'videos': videos,
                },
                ensure_ascii=False,
            )

        return JSONCodec.dumps({'status': 'success', 'videos': videos}, ensure_ascii=False)
    except Exception as e:
        log.exception(f'generate_video error: {e}')
        return JSONCodec.dumps({'error': str(getattr(e, 'detail', None) or e)})


# User input tools


async def ask_user(
    questions: list[dict],
    allow_other: bool = True,
    timeout_ms: int = 120_000,
    __event_call__: callable = None,
) -> str:
    """
    Ask the user clarifying questions before continuing.
    Use this when the next step depends on user intent, preference, or a tradeoff that cannot be inferred safely.
    Call it on its own, not alongside other tools.

    :param questions: 1-3 question objects, each with id, header, question, and 2-3 options. Each option needs label and description.
        List the option you recommend first; the UI labels the first option Recommended.
    :param allow_other: Whether users may enter a free-form answer instead of choosing one of the options
    :param timeout_ms: How long the browser should keep the prompt open before cancelling it
    :return: JSON with status and answers keyed by question id
    """
    try:
        if not isinstance(questions, list):
            raise ValueError('ask_user questions must be an array of question objects.')
        if not 1 <= len(questions) <= 3:
            raise ValueError('ask_user requires 1-3 questions.')

        normalized_questions = []
        seen_ids = set()
        for index, question in enumerate(questions):
            if not isinstance(question, dict):
                raise ValueError('Each question must be an object.')

            question_id = str(question.get('id') or '').strip()[:64]
            if not question_id:
                raise ValueError('Each question requires a non-empty id.')
            if question_id in seen_ids:
                raise ValueError(f'Duplicate question id: {question_id}')
            seen_ids.add(question_id)

            options = question.get('options')
            if not isinstance(options, list) or not 2 <= len(options) <= 3:
                raise ValueError('Each question requires 2-3 options.')

            normalized_options = []
            for option in options:
                if not isinstance(option, dict):
                    raise ValueError('Each option must be an object.')

                label = str(option.get('label') or '').strip()[:80]
                description = str(option.get('description') or '').strip()[:240]
                if not label or not description:
                    raise ValueError('Each option requires a label and description.')

                normalized_options.append(
                    {
                        'label': label,
                        'description': description,
                    }
                )

            question_text = str(question.get('question') or '').strip()[:500]
            if not question_text:
                raise ValueError('Each question requires question text.')

            normalized_questions.append(
                {
                    'id': question_id,
                    'header': str(question.get('header') or '').strip()[:48] or f'Question {index + 1}',
                    'question': question_text,
                    'options': normalized_options,
                    'allow_other': bool(question.get('allow_other', allow_other)),
                }
            )

        if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not 60_000 <= timeout_ms <= 240_000:
            timeout_ms = 120_000

        if __event_call__ is None:
            return JSONCodec.dumps(
                {
                    'status': 'error',
                    'error': 'User input requires an active browser session with WebSocket connection.',
                },
                ensure_ascii=False,
            )

        output = await __event_call__(
            {
                'type': 'request:user_input',
                'data': {
                    'questions': normalized_questions,
                    'allow_other': allow_other,
                    'timeout_ms': timeout_ms,
                },
            }
        )

        if not isinstance(output, dict):
            return JSONCodec.dumps({'status': 'error', 'error': 'Invalid user input response.'}, ensure_ascii=False)
        if output.get('error'):
            return JSONCodec.dumps({'status': 'error', 'error': output.get('error')}, ensure_ascii=False)
        if output.get('status') == 'cancelled':
            return JSONCodec.dumps({'status': 'cancelled', 'answers': {}}, ensure_ascii=False)

        return JSONCodec.dumps(
            {
                'status': 'answered',
                'answers': output.get('answers', {}),
            },
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'ask_user error: {e}')
        return JSONCodec.dumps({'status': 'error', 'error': str(e)}, ensure_ascii=False)


# Code interpreter tools


async def execute_code(
    code: str,
    __request__: Request = None,
    __user__: dict = None,
    __event_emitter__: callable = None,
    __event_call__: callable = None,
    __chat_id__: str = None,
    __message_id__: str = None,
    __metadata__: dict = None,
) -> str:
    """
    Execute Python code in a sandboxed environment and return the output.
    Use this to perform calculations, data analysis, generate visualizations,
    or run any Python code that would help answer the user's question.

    :param code: The Python code to execute
    :return: JSON with stdout, stderr, and result from execution
    """
    from uuid import uuid4

    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        # Sanitize code (strips ANSI codes and markdown fences)
        code = sanitize_code(code)

        # Import blocked modules from config (same as middleware)
        from open_webui.config import CODE_INTERPRETER_BLOCKED_MODULES

        # Add import blocking code if there are blocked modules
        if CODE_INTERPRETER_BLOCKED_MODULES:
            import textwrap

            blocking_code = textwrap.dedent(
                f"""
                import builtins

                BLOCKED_MODULES = {CODE_INTERPRETER_BLOCKED_MODULES}

                _real_import = builtins.__import__
                def restricted_import(name, globals=None, locals=None, fromlist=(), level=0):
                    if name.split('.')[0] in BLOCKED_MODULES:
                        importer_name = globals.get('__name__') if globals else None
                        if importer_name == '__main__':
                            raise ImportError(
                                f"Direct import of module {{name}} is restricted."
                            )
                    return _real_import(name, globals, locals, fromlist, level)

                builtins.__import__ = restricted_import
                """
            )
            code = blocking_code + '\n' + code

        engine = await Config.get('code_interpreter.engine', 'pyodide')
        if engine == 'pyodide':
            # Execute via frontend pyodide using bidirectional event call
            if __event_call__ is None:
                return JSONCodec.dumps(
                    {'error': 'Event call not available. WebSocket connection required for pyodide execution.'}
                )

            output = await __event_call__(
                {
                    'type': 'execute:python',
                    'data': {
                        'id': str(uuid4()),
                        'code': code,
                        'session_id': (__metadata__.get('session_id') if __metadata__ else None),
                        'files': (__metadata__.get('files', []) if __metadata__ else []),
                    },
                }
            )

            # Parse the output - pyodide returns dict with stdout, stderr, result
            if isinstance(output, dict):
                # Handle error responses from event_caller (e.g. session disconnected, timeout)
                if output.get('error') and not output.get('stdout') and not output.get('result'):
                    stderr = output['error']
                    stdout = ''
                    result = ''
                else:
                    stdout = output.get('stdout', '')
                    stderr = output.get('stderr', '')
                    result = output.get('result', '')
            else:
                stdout = ''
                stderr = ''
                result = str(output) if output else ''

        elif engine == 'jupyter':
            from open_webui.utils.code_interpreter import execute_code_jupyter

            jupyter_auth = await Config.get('code_interpreter.jupyter.auth')

            output = await execute_code_jupyter(
                await Config.get('code_interpreter.jupyter.url'),
                code,
                (await Config.get('code_interpreter.jupyter.auth_token') if jupyter_auth == 'token' else None),
                (await Config.get('code_interpreter.jupyter.auth_password') if jupyter_auth == 'password' else None),
                await Config.get('code_interpreter.jupyter.timeout'),
            )

            stdout = output.get('stdout', '')
            stderr = output.get('stderr', '')
            result = output.get('result', '')

        else:
            return JSONCodec.dumps({'error': f'Unknown code interpreter engine: {engine}'})

        # Handle image outputs (base64 encoded) - replace with uploaded URLs
        # Get actual user object for image upload (upload_image requires user.id attribute)
        if __user__ and __user__.get('id'):
            from open_webui.models.users import Users
            from open_webui.utils.files import get_image_url_from_base64

            user = await Users.get_user_by_id(__user__['id'])

            # Extract and upload images from stdout
            if stdout and isinstance(stdout, str):
                stdout_lines = stdout.split('\n')
                for idx, line in enumerate(stdout_lines):
                    if 'data:image/png;base64' in line:
                        image_url = await get_image_url_from_base64(
                            __request__,
                            line,
                            __metadata__ or {},
                            user,
                        )
                        if image_url:
                            stdout_lines[idx] = f'![Output Image]({image_url})'
                stdout = '\n'.join(stdout_lines)

            # Extract and upload images from result
            if result and isinstance(result, str):
                result_lines = result.split('\n')
                for idx, line in enumerate(result_lines):
                    if 'data:image/png;base64' in line:
                        image_url = await get_image_url_from_base64(
                            __request__,
                            line,
                            __metadata__ or {},
                            user,
                        )
                        if image_url:
                            result_lines[idx] = f'![Output Image]({image_url})'
                result = '\n'.join(result_lines)

        response = {
            'status': 'success',
            'stdout': stdout,
            'stderr': stderr,
            'result': result,
        }

        return JSONCodec.dumps(response, ensure_ascii=False)
    except Exception as e:
        log.exception(f'execute_code error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def run_program(
    code: str,
    __request__: Request = None,
    __user__: dict = None,
    __event_call__: callable = None,
    __metadata__: dict = None,
    __messages__: list = None,
) -> str:
    """
    Run a short Python program that calls your other tools, and return what it prints.
    Use it when the work needs many tool calls whose raw results you only need a summary of: scan, count,
    filter or rank across many items. For one or a few calls, or when you need to read the content yourself,
    call the tools directly.
    Call a tool with its exact name and arguments from your tool list, for example
    `await tools["search_chats"](query="docker")`, and run independent calls together with
    `await asyncio.gather(...)` (no keyword arguments). A result that is a JSON object or array arrives decoded;
    any other result arrives as one string.
    Do the work in the program and print only the computed answer (counts, the matching items, the top
    entries), never whole tool results: only what the program prints or returns comes back to you.
    asyncio, json, re, math, collections, itertools and datetime are already imported. Modules such as ast are
    missing, and nothing can read files or the network, not even os or open(), so all data comes through tools.
    At most 500 tool calls one after another.
    If a program fails, fix it and run it again. For data analysis with packages, use execute_code instead.

    :param code: Python source. Top-level await and return are allowed.
    :return: JSON with stdout, stderr, and the program's return value
    """
    from uuid import uuid4

    from pydantic_monty import AsyncMonty, MontyError

    from open_webui.utils.middleware import execute_tool_call, process_tool_result
    from open_webui.utils.tool_permissions import ToolApprovalRequired

    callable_names = [
        name
        for name, tool in __metadata__['tools'].items()
        if name not in ('run_program', 'ask_user') and 'callable' in tool
    ]

    async def call_tool(name: str, arguments: dict | None = None):
        # OpenAI models address their tools as `functions.<name>`; tool names cannot contain dots.
        name = name.removeprefix('functions.')
        if name not in __metadata__['tools']:
            return f'Error: No tool named "{name}". Use the exact name from your tool list.'
        if name not in callable_names:
            return f'Error: Tool "{name}" cannot be called from a program.'
        # Approving the program approves the tools it calls.
        tool_call = {
            'call_id': f'call_{uuid4().hex[:24]}',
            'name': name,
            'arguments': JSONCodec.dumps(arguments or {}),
            'approved': True,
        }
        try:
            _, result, _, tool_type = await execute_tool_call(
                {'messages': __messages__ or []}, __metadata__, __event_call__, tool_call
            )
        except ToolApprovalRequired:
            return f'Error: {name} needs approval. Call it directly, not from a program.'
        result, _, _ = await process_tool_result(
            __request__, name, result, tool_type, __metadata__, UserModel(**__user__), truncate=False
        )
        try:
            decoded = JSONCodec.loads(result)
        except (JSONCodec.JSONDecodeError, TypeError):
            return result
        # Text that happens to be valid JSON, like a file holding `1`, stays text.
        return decoded if isinstance(decoded, (dict, list)) else result

    # On its own line: a program may start with `def` or `for`, which cannot follow `;`.
    prelude = (
        'import asyncio, json, re, math, collections, itertools, datetime\n'
        'tools = {n: (lambda n: lambda _arguments={}, **kw: call_tool(n, {**_arguments, **kw}))(n) '
        f'for n in {callable_names!r}}}\n'
    )

    output = {'stdout': [], 'stderr': []}
    result = None
    try:
        async with AsyncMonty() as pool:
            async with pool.checkout(
                limits={'max_feed_duration_secs': float(await Config.get('chat.programmatic_tool_calling.timeout'))}
            ) as session:
                result = await session.feed_run(
                    prelude + code,
                    external_lookup={'call_tool': call_tool},
                    print_callback=lambda stream, text: output[stream].append(text),
                )
    except MontyError as e:
        output['stderr'].append(str(e))
    except Exception as e:
        log.exception(f'run_program error: {e}')
        return JSONCodec.dumps({'error': str(e)})

    return JSONCodec.dumps(
        {
            'status': 'error' if output['stderr'] else 'success',
            'stdout': ''.join(output['stdout']),
            'stderr': ''.join(output['stderr']),
            'result': result,
        },
        ensure_ascii=False,
        default=str,
    )


# Memory tools


async def list_memory_paths(
    query: str = '',
    count: int = 100,
    type: str = 'all',
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    List saved memory paths to find existing memory groups before writing or moving memories.

    :param query: Optional query to filter memory paths or contents
    :param count: Maximum number of paths to return
    :param type: "user", "context", or "all"
    :return: JSON with memory paths, counts, children, and update times
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None
        result = await _list_memory_paths(
            __request__,
            ListMemoryPathsForm(
                query=query or None,
                type=type if type in {'user', 'context', 'all'} else 'all',
                limit=count,
            ),
            user,
        )
        return JSONCodec.dumps(result, ensure_ascii=False)
    except Exception as e:
        log.exception(f'list_memory_paths error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def read_memory_path(
    path: str,
    count: int = 50,
    type: str = 'all',
    include_children: bool = True,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Read saved memories at a memory path, including nearby parent and child paths.

    :param path: Memory path to read
    :param count: Maximum number of memories to return
    :param type: "user", "context", or "all"
    :param include_children: Include memories under child paths
    :return: JSON with parent paths, child paths, and memories at the path
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None
        result = await _read_memory_path(
            __request__,
            ReadMemoryPathForm(
                path=path,
                type=type if type in {'user', 'context', 'all'} else 'all',
                include_children=include_children,
                limit=count,
            ),
            user,
        )
        return JSONCodec.dumps(result, ensure_ascii=False)
    except Exception as e:
        log.exception(f'read_memory_path error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def search_memories(
    query: str = '',
    count: int = 5,
    type: str = 'all',
    path: Optional[str] = None,
    memory_id: Optional[str] = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search or browse saved memories by content, path, type, or memory ID.

    :param query: Exact text to find in a memory or its path, so use one word; empty lists recent memories
    :param count: Number of memories to return (default 5)
    :param type: "user", "context", or "all"
    :param path: Optional memory path to search around
    :param memory_id: Optional exact memory ID to read
    :return: JSON with matching memories and their dates
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None

        memories = await _search_memories(
            __request__,
            SearchMemoriesForm(
                query=query or None,
                type=type if type in {'user', 'context', 'all'} else 'all',
                path=path,
                memory_id=memory_id,
                limit=count,
            ),
            user,
        )

        if not memories:
            return JSONCodec.dumps([])

        return JSONCodec.dumps(
            [
                {
                    'id': memory.id,
                    'type': memory.type,
                    'path': memory.path,
                    'content': memory.content,
                    **({'added_by': memory.user.name} if memory.folder_id and memory.user else {}),
                    'created_at': time.strftime('%Y-%m-%d', time.localtime(memory.created_at)),
                    'updated_at': time.strftime('%Y-%m-%d', time.localtime(memory.updated_at)),
                }
                for memory in memories
            ],
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'search_memories error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def update_memory(
    operations: list[dict],
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
) -> str:
    """
    Apply a batch of memory changes after learning enduring information.

    Use type "user" for facts, preferences, or instructions about the user.
    Use type "context" for other durable context that may help future chats.
    Do not save one-off activity, meals, routine daily events, temporary mood, or other short-lived details
    unless the user explicitly asks you to remember them.
    Path is optional. Use it as a stable memory address to group related memories.
    Prefer an existing path from list_memory_paths when one fits.
    Leave path empty when no useful grouping is clear. Leave path out of a replace to keep it.
    In a folder's chat, added memories are shared with everyone who can open the folder, so do not copy
    personal details from the user's account memories into them.

    Operation shapes:
    - {"action": "add", "content": "...", "type": "user"|"context", "path": "..."}
    - {"action": "replace", "id": "...", "content": "...", "type": "user"|"context", "path": "..."}
    - {"action": "move", "id": "...", "path": "..."}
    - {"action": "remove", "id": "..."}

    :param operations: Memory operations to apply in one request
    :return: JSON with operation results
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None
        operation_results = await apply_memory_updates(
            __request__,
            UpdateMemoriesForm(operations=operations),
            user,
            metadata=__metadata__,
        )
        return JSONCodec.dumps(operation_results, ensure_ascii=False)
    except Exception as e:
        log.exception(f'update_memory error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def list_memories(
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    List all stored memories this chat can see, including IDs and timestamps.

    :return: JSON list of all memories with id, content, and dates
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    try:
        user = UserModel(**__user__) if __user__ else None

        memories = await get_request_chat_memories(__request__, user)

        if memories:
            memory_rows = [
                {
                    'id': m.id,
                    'type': m.type,
                    'path': m.path,
                    'content': m.content,
                    **({'added_by': m.user.name} if m.folder_id and m.user else {}),
                    'created_at': time.strftime('%Y-%m-%d %H:%M', time.localtime(m.created_at)),
                    'updated_at': time.strftime('%Y-%m-%d %H:%M', time.localtime(m.updated_at)),
                }
                for m in memories
            ]
            return JSONCodec.dumps(memory_rows, ensure_ascii=False)
        else:
            return JSONCodec.dumps([])
    except Exception as e:
        log.exception(f'list_memories error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Notes tools


async def search_notes(
    query: str,
    count: int = 5,
    start_timestamp: Optional[int] = None,
    end_timestamp: Optional[int] = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search the user's saved notes by title and content.

    :param query: The search query to find matching notes
    :param count: Maximum number of results to return (default: 5)
    :param start_timestamp: Only include notes updated after this Unix timestamp (seconds)
    :param end_timestamp: Only include notes updated before this Unix timestamp (seconds)
    :return: JSON with matching notes containing id, title, and content snippet
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        query = query[:500]
        user_id = __user__.get('id')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]

        # Convert timestamps to nanoseconds for comparison
        start_ts = start_timestamp * 1_000_000_000 if start_timestamp else None
        end_ts = end_timestamp * 1_000_000_000 if end_timestamp else None

        result = await Notes.search_notes(
            user_id=user_id,
            filter={
                'query': query,
                'user_id': user_id,
                'group_ids': user_group_ids,
                'permission': 'read',
                'start_timestamp': start_ts,
                'end_timestamp': end_ts,
            },
            skip=0,
            limit=count,
        )

        notes = []
        for note in result.items:
            # Extract a snippet from the matching page.
            page = matching_page(note.data, query)
            content_snippet = ''
            if page['content'].get('md'):
                md_content = page['content']['md']
                content_lower = md_content.lower()

                # Find the first matching word to center the snippet around.
                search_words = limit_search_terms(query.lower().split())
                match_pos = -1
                match_len = len(query)
                for word in search_words:
                    found_pos = content_lower.find(word)
                    if found_pos != -1:
                        match_pos = found_pos
                        match_len = len(word)
                        break

                if match_pos != -1:
                    snippet_start = max(0, match_pos - 50)
                    snippet_end = min(len(md_content), match_pos + match_len + 100)
                    content_snippet = (
                        ('...' if snippet_start > 0 else '')
                        + md_content[snippet_start:snippet_end]
                        + ('...' if snippet_end < len(md_content) else '')
                    )
                else:
                    content_snippet = md_content[:150] + ('...' if len(md_content) > 150 else '')

            notes.append(
                {
                    'id': note.id,
                    'title': note.title,
                    'snippet': content_snippet,
                    'page_id': page['id'],
                    'page_title': page['title'],
                    'url': f'/notes/{note.id}?page={page["id"]}',
                    'updated_at': note.updated_at,
                }
            )

        return JSONCodec.dumps(notes, ensure_ascii=False)
    except Exception as e:
        log.exception(f'search_notes error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def _chat_folder_id(metadata: dict | None, user_id: str) -> str | None:
    """The chat's folder, if the user may add to it."""
    metadata = metadata or {}
    chat_id = metadata.get('chat_id')
    # The folder's members cannot see a temporary chat, so what it makes stays private too.
    if is_temporary_chat_id(chat_id):
        return None
    chat = await Chats.get_chat_metadata_by_id(chat_id) if is_saved_chat_id(chat_id) else None
    # Sub-agent chats have no saved folder; theirs comes with the request.
    folder_id = (chat and chat.folder_id) or metadata.get('folder_id')
    return folder_id if folder_id and await has_folder_write_access(user_id, folder_id) else None


def _note_pages(data: dict) -> list[dict]:
    return [{'id': page['id'], 'title': page['title'], 'parent_id': page.get('parent_id')} for page in data['pages']]


async def manage_note(
    method: Literal['view', 'create', 'update'],
    note_id: Optional[str] = None,
    content: Optional[str] = None,
    operations: Optional[list[dict]] = None,
    title: Optional[str] = None,
    page_id: Optional[str] = None,
    folder: bool = True,
    open: Optional[bool] = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __event_emitter__: callable = None,
) -> str:
    """
    View, create, or update a note.

    view reads a note: its markdown content, pages, properties, links, and backlinks. Omit page_id to see the complete note and its page directory.
    create makes a new standalone note from title and content, never a page inside an existing note. In a saved chat inside a folder, the note goes in that folder and everyone who can open the folder can see it, unless folder is false; otherwise it is private.
    update edits one existing page returned by view, replacing the whole markdown content, exact text, or character ranges. View the note before editing, and read again if it changes meanwhile.
    This tool cannot create, rename, or delete pages inside an existing note.
    Prefer "replace_text" when only part of the note changes. Supply either find or start/end, not both.
    find is non-empty, literal, and case-sensitive.
    Text matches are non-overlapping. Multiple matches require a 0-indexed occurrence or replace_all=true;
    otherwise nothing is changed and match offsets and context are returned.
    A "replace" operation must be the only operation in the request.
    start and end are 0-indexed character offsets into the markdown content from view.
    end is exclusive.
    Offsets never shift as operations are applied.
    Ranges must not overlap.
    expected is optional. When set, the request is rejected if the range's current text does not match it.
    "replace_range" is a deprecated alias for the start/end form of "replace_text".

    :param method: view, create or update
    :param note_id: The ID of the note to view or update. Not for create.
    :param content: The markdown content: the new note, or the whole note for a whole-note update
    :param operations: Optional note operations:
    - {"action": "replace", "content": "..."}
    - {"action": "replace_text", "start": 0, "end": 10, "content": "...", "expected": "..."}
    - {"action": "replace_text", "find": "old text", "content": "new text", "occurrence": 0, "replace_all": false}
    :param title: The new note's title, or a new note title on update (optional)
    :param page_id: Existing page ID from view; required to update notes with multiple pages. Not for create. Use the active page_id supplied in the request unless the user selects another page
    :param folder: For create: false keeps it out of the chat's folder, though people who can open the folder can still read this chat
    :param open: Open the note beside the chat. Create and update open it unless this is false; view opens it only when true
    :return: JSON with the note, or success status and updated note info
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.notes import NoteForm, NoteUpdateForm

        user_id = __user__.get('id')
        if method == 'view':
            note = await Notes.get_note_by_id(note_id) if note_id else None
            if not note:
                return JSONCodec.dumps({'error': 'Note not found', 'code': 'not_found'})
            if __user__.get('role') != 'admin' and not await has_note_access(user_id, note, 'read'):
                return JSONCodec.dumps({'error': 'Access denied'})
            if open and __event_emitter__:
                await __event_emitter__({'type': 'chat:tab:open', 'data': {'href': f'/notes/{note.id}'}})

            try:
                page = get_page(note.data, page_id or None) if page_id or len(note.data['pages']) == 1 else None
            except NotePageConflict:
                return JSONCodec.dumps({'error': 'Page not found', 'pages': _note_pages(note.data)}, ensure_ascii=False)
            content = page['content'].get('md', '') if page else note.data['content'].get('md', '')
            # Keep the version read by this tool run out of the model-facing interface.
            if not hasattr(__request__.state, 'note_page_revisions'):
                __request__.state.note_page_revisions = {}
            for read_page in [page] if page else note.data['pages']:
                __request__.state.note_page_revisions[(user_id, note.id, read_page['id'])] = read_page.get(
                    'revision', 0
                )

            # Links and backlinks let the model walk the note graph with this same tool.
            groups = await Groups.get_groups_by_member_id(user_id, include_inherited=True)
            filter = {'user_id': user_id, 'group_ids': [group.id for group in groups]}
            backlinks = await Notes.get_backlinks(note.id, page['id'] if page else None, filter)
            return JSONCodec.dumps(
                {
                    'id': note.id,
                    'title': note.title,
                    'content': content,
                    'page_id': page['id'] if page else None,
                    'page_title': page['title'] if page else None,
                    'pages': _note_pages(note.data),
                    'properties': (note.meta or {}).get('properties') or {},
                    'links': [
                        {k: link[k] for k in ('target_note_id', 'target_page_id', 'target_block_id', 'kind')}
                        for read_page in ([page] if page else note.data['pages'])
                        for link in get_content_links(read_page['content'])
                    ],
                    'backlinks': [
                        {k: link[k] for k in ('note_id', 'note_title', 'page_id', 'page_title', 'context')}
                        for link in backlinks
                    ],
                    'updated_at': note.updated_at,
                    'created_at': note.created_at,
                },
                ensure_ascii=False,
            )

        if method == 'create':
            if note_id or page_id:
                return JSONCodec.dumps(
                    {
                        'error': 'note_id and page_id are only for update; create makes a new standalone note and cannot add pages to an existing note',
                        'code': 'invalid_arguments',
                    }
                )
            if not title or content is None:
                return JSONCodec.dumps({'error': 'create needs title and content', 'code': 'content_required'})
            folder_id = await _chat_folder_id(__metadata__, user_id) if folder else None
            # No grants of its own - only the owner and the folder's members can access
            form = NoteForm(title=title, data={'content': {'md': content}}, folder_id=folder_id, access_grants=[])
            editor = await Users.get_user_by_id(user_id)
            if not editor or not await has_access_to_note_files(None, get_content_files(form.data['content']), editor):
                return JSONCodec.dumps({'error': 'Cannot attach files you cannot access'})
            new_note = await Notes.insert_new_note(user_id, form)
            if not new_note:
                return JSONCodec.dumps({'error': 'Failed to create note'})
            if open is not False and __event_emitter__:
                await __event_emitter__({'type': 'chat:tab:open', 'data': {'href': f'/notes/{new_note.id}'}})
            return JSONCodec.dumps(
                {
                    'status': 'success',
                    'id': new_note.id,
                    'title': new_note.title,
                    'folder_id': new_note.folder_id,
                    'created_at': new_note.created_at,
                },
                ensure_ascii=False,
            )

        if method != 'update':
            return JSONCodec.dumps(
                {
                    'error': 'method must be view, create or update; manage_note cannot create, rename, or delete pages',
                    'code': 'invalid_method',
                }
            )

        note = await Notes.get_note_by_id(note_id) if note_id else None

        if not note:
            return JSONCodec.dumps({'error': 'Note not found', 'code': 'not_found'})

        if __user__.get('role') != 'admin' and not await has_note_access(user_id, note, 'write'):
            return JSONCodec.dumps({'error': 'Write access denied', 'code': 'write_access_denied'})

        page_id = page_id or None
        try:
            page = get_page(note.data, page_id)
        except NotePageConflict:
            if page_id is None:
                raise
            return JSONCodec.dumps(
                {
                    'error': 'Page not found. manage_note can only update existing pages and cannot create new pages',
                    'code': 'page_not_found',
                    'pages': _note_pages(note.data),
                },
                ensure_ascii=False,
            )
        page_id = page['id']
        read_revisions = getattr(__request__.state, 'note_page_revisions', {})
        read_key = (user_id, note.id, page_id)
        if read_key not in read_revisions:
            return JSONCodec.dumps({'error': 'View this page with manage_note before editing', 'code': 'read_required'})
        read_revision = read_revisions[read_key]
        if read_revision != page.get('revision', 0):
            raise NotePageConflict('Page changed since you read it. View it again before editing')
        current_content = page['content'].get('md') or ''
        applied_operation_count = 0
        range_operations = []
        if operations is not None:
            if not isinstance(operations, list) or len(operations) == 0:
                return JSONCodec.dumps({'error': 'operations must be a non-empty list', 'code': 'invalid_operations'})

            for idx, operation in enumerate(operations):
                if not isinstance(operation, dict):
                    return JSONCodec.dumps(
                        {'error': 'each operation must be an object', 'code': 'invalid_operation', 'index': idx}
                    )

                action = operation.get('action')
                replacement = operation.get('content')

                if action == 'replace':
                    if len(operations) != 1:
                        return JSONCodec.dumps(
                            {
                                'error': 'replace operation must be the only operation',
                                'code': 'invalid_operations',
                                'index': idx,
                            }
                        )
                    if not isinstance(replacement, str):
                        return JSONCodec.dumps(
                            {
                                'error': 'replace operation content must be a string',
                                'code': 'invalid_content',
                                'index': idx,
                            }
                        )
                    content = replacement
                    applied_operation_count = 1
                    break

                if action not in ('replace_range', 'replace_text'):
                    return JSONCodec.dumps(
                        {'error': 'unknown operation action', 'code': 'invalid_action', 'index': idx, 'action': action}
                    )

                if not isinstance(replacement, str):
                    return JSONCodec.dumps(
                        {'error': 'operation content must be a string', 'code': 'invalid_content', 'index': idx}
                    )
                if action == 'replace_text' and 'find' in operation:
                    if 'start' in operation or 'end' in operation:
                        return JSONCodec.dumps(
                            {
                                'error': 'use either find or start/end, not both',
                                'code': 'invalid_operation',
                                'index': idx,
                            }
                        )
                    find = operation.get('find')
                    occurrence = operation.get('occurrence')
                    replace_all = operation.get('replace_all', False)
                    if not isinstance(find, str) or not find:
                        return JSONCodec.dumps(
                            {'error': 'find must be a non-empty string', 'code': 'invalid_find', 'index': idx}
                        )
                    if (
                        type(replace_all) is not bool
                        or (occurrence is not None and (type(occurrence) is not int or occurrence < 0))
                        or (replace_all and occurrence is not None)
                    ):
                        return JSONCodec.dumps(
                            {
                                'error': 'use a non-negative occurrence or replace_all boolean',
                                'code': 'invalid_occurrence',
                                'index': idx,
                            }
                        )

                    matches = []
                    start = current_content.find(find)
                    while start != -1:
                        end = start + len(find)
                        matches.append({'start': start, 'end': end})
                        start = current_content.find(find, end)

                    if not matches:
                        return JSONCodec.dumps({'error': 'Text not found', 'code': 'text_not_found', 'index': idx})
                    if occurrence is not None and occurrence >= len(matches):
                        return JSONCodec.dumps(
                            {'error': 'occurrence is out of bounds', 'code': 'invalid_occurrence', 'index': idx}
                        )
                    if len(matches) > 1 and occurrence is None and not replace_all:
                        return JSONCodec.dumps(
                            {
                                'error': 'Multiple matches; specify occurrence or replace_all',
                                'code': 'ambiguous_match',
                                'index': idx,
                                'matches': [
                                    {
                                        **match,
                                        'context': current_content[max(0, match['start'] - 50) : match['end'] + 50],
                                    }
                                    for match in matches
                                ],
                            },
                            ensure_ascii=False,
                        )
                    if occurrence is not None:
                        matches = [matches[occurrence]]
                    range_operations.extend({**match, 'content': replacement} for match in matches)
                    continue

                start = operation.get('start')
                end = operation.get('end')
                expected = operation.get('expected')
                if not isinstance(start, int) or not isinstance(end, int):
                    return JSONCodec.dumps(
                        {'error': 'operation start and end must be integers', 'code': 'invalid_range', 'index': idx}
                    )
                if start < 0 or end < start or end > len(current_content):
                    return JSONCodec.dumps(
                        {'error': 'operation range is out of bounds', 'code': 'range_out_of_bounds', 'index': idx}
                    )
                if expected is not None and current_content[start:end] != expected:
                    return JSONCodec.dumps(
                        {
                            'error': 'operation expected text does not match current content',
                            'code': 'expected_mismatch',
                            'index': idx,
                        }
                    )

                range_operations.append({'start': start, 'end': end, 'content': replacement})

            range_operations.sort(key=lambda operation: operation['start'])
            previous_end = 0
            for idx, operation in enumerate(range_operations):
                if operation['start'] < previous_end:
                    return JSONCodec.dumps(
                        {'error': 'operation ranges must not overlap', 'code': 'overlapping_operations', 'index': idx}
                    )
                previous_end = operation['end']

            if range_operations:
                content = current_content
                for operation in reversed(range_operations):
                    content = content[: operation['start']] + operation['content'] + content[operation['end'] :]
                applied_operation_count = len(range_operations)
        elif content is None:
            return JSONCodec.dumps({'error': 'content or operations is required', 'code': 'content_required'})

        update_data = {
            'page_id': page_id,
            'page_revision': read_revision,
            'data': {
                'content': {
                    'json': None,
                    'html': '',
                    'md': content,
                },
            },
        }
        if title:
            update_data['title'] = title

        editor = await Users.get_user_by_id(__user__['id'])
        if not editor or not await has_access_to_note_files(
            note, get_content_files(update_data['data']['content']), editor
        ):
            return JSONCodec.dumps({'error': 'Cannot attach files you cannot access'})
        form = NoteUpdateForm(**update_data)
        updated_note = await Notes.update_note_by_id(note_id, form)

        if not updated_note:
            return JSONCodec.dumps({'error': 'Failed to update note', 'code': 'update_failed'})

        read_revisions[read_key] = get_page(updated_note.data, page_id).get('revision', 0)
        await close_changed_note_documents(note, updated_note)
        await _emit_note_updated(__request__, __user__, updated_note)
        if open is not False and __event_emitter__:
            await __event_emitter__(
                {'type': 'chat:tab:open', 'data': {'href': f'/notes/{updated_note.id}?page={quote(page_id)}'}}
            )

        return JSONCodec.dumps(
            {
                'status': 'success',
                'id': updated_note.id,
                'page_id': page_id,
                'title': updated_note.title,
                'updated_at': updated_note.updated_at,
                'applied_operation_count': applied_operation_count,
                'applied_ranges': [{'start': op['start'], 'end': op['end']} for op in range_operations],
            },
            ensure_ascii=False,
        )
    except NotePageConflict as e:
        return JSONCodec.dumps({'error': str(e), 'code': 'page_conflict'})
    except Exception as e:
        log.exception(f'manage_note error: {e}')
        return JSONCodec.dumps({'error': str(e), 'code': 'unexpected_error'})


# Canvas tools


async def search_canvases(
    query: str = '',
    count: int = 10,
    __user__: dict = None,
) -> str:
    """
    Find canvases (whiteboards of boxes, arrows and drawings) the user can open, by title or by the text on them.

    :param query: Words to match in a canvas's title or text; empty lists the most recently changed
    :param count: Maximum number of canvases to return (default: 10)
    :return: JSON list of canvases with id, title and when they last changed
    """
    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})
    try:
        from open_webui.models.canvases import Canvases

        user_id = __user__.get('id')
        group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]
        result = await Canvases.search_canvases(
            user_id,
            {'query': query, 'user_id': user_id, 'group_ids': group_ids, 'permission': 'read'},
            limit=max(1, min(count, 50)),
        )
        return JSONCodec.dumps(
            [
                {
                    'id': canvas.id,
                    'title': canvas.title,
                    'url': f'/canvases/{canvas.id}',
                    'updated_at': canvas.updated_at,
                }
                for canvas in result.items
            ],
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'search_canvases error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def manage_canvas(
    method: Literal['view', 'screenshot', 'create', 'update', 'delete'],
    id: Optional[str] = None,
    title: Optional[str] = None,
    operations: Optional[list[dict]] = None,
    ids: Optional[list[str]] = None,
    folder: bool = True,
    open: Optional[bool] = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __event_emitter__: callable = None,
    __event_call__: callable = None,
) -> str | dict:
    """
    View, screenshot, create, update or delete a canvas: a shared whiteboard of nodes (boxes, sticky notes, groups, images, files, drawings, live HTML pages, artifacts) and edges (arrows) that people edit live.

    When the user says "this" or "here", or asks about something on the canvas, view it before you answer: they may have drawn on it or selected something since you last looked.
    view returns every node and edge, what people changed since you last viewed it in this chat (who, and each changed field), and the ids the user has selected, so "change this" means the selection. Drawings and lines are described by what they touch, and on an image by which part of it they mark. It also returns people's comments, each with its replies and the id of the node it is on (or the x and y it is at). An HTML node's own html comes only when its id is in ids.
    screenshot returns a picture of the whole canvas, or a close look at the area of the elements in ids. Use it to check how your changes look, to see images, or to read handwriting and sketches. It is exact while the canvas is open in the user's browser, and drawn from the saved canvas otherwise.
    create makes a new canvas from title and optional operations. In a saved chat inside a folder, it goes in that folder and everyone who can open the folder can see it, unless folder is false; otherwise it is private. update applies operations to an existing canvas. delete removes it.
    Operations apply all or none, in order, and the result says what each one did. Ids are short strings; give your own (like "auth") to refer to them later in the same request.
    - {"action": "mermaid", "source": "flowchart TD\n A[Client] --> B{Auth?}"}: a Mermaid flowchart (graph) or sequenceDiagram becomes editable nodes and edges, laid out for you. Prefer this for diagrams.
    - {"action": "add_node", "node": {"id": "auth", "text": "Auth service", "shape": "rectangle", "color": "4"}}
    - {"action": "add_edge", "edge": {"fromNode": "api", "toNode": "auth", "label": "token", "dashed": false}}
    - {"action": "draw", "around": "auth", "color": "1"}: circle a node by hand, to point it out
    - {"action": "draw", "path": "M0 40 C20 0 60 0 80 40 M20 60 L60 60", "x": 300, "y": 0}: draw freehand with a pen that follows SVG path data, moved to x and y. Use it for sketches and marks, not for diagrams. Put one color's strokes in one path, and everything you want to move as one thing. With "on": "photo", the path is measured from that node's top left corner and the drawing stays on it. Optional: color, strokeWidth (default 2), tool ("pen" or "highlighter"), id
    - {"action": "add_node", "node": {"id": "photo", "type": "file", "file": "/api/v1/files/.../content", "width": 400}}: place an image by its URL, such as one from generate_image or an attached image. It keeps its proportions; leave out width for its full size
    - {"action": "add_node", "node": {"id": "bracket", "type": "file", "file": "/home/user/bracket.glb"}}: place any file by its URL or its absolute path on the selected machine, shown in a preview people can use: 3D models (GLB, STL, OBJ, PLY), PDF, Word, Excel, PowerPoint, CSV, Markdown, notebooks, code, video, audio. A file from a machine stays linked: while its owner has the canvas open, saving over the file there updates it here, so edit or export to the same path instead of adding it again. To update it yourself, give file again. Use formats people can view here: export STEP and other CAD files as GLB or STL
    - {"action": "add_node", "node": {"id": "tip", "type": "html", "label": "Tip calculator", "html": "<style>...</style><label>Bill <input id=bill></label><script>...</script>", "width": 360}}: draw a live, working page right on the canvas, with no artifact. Use it for what boxes can't show: interface mockups, charts, calculators, animations, games. Write one self-contained fragment with inline CSS and classic inline scripts, at most 256 KiB: it has no network, outside files or storage, and images must be data URIs or SVG. new Chart(...) loads Chart.js by itself; put its canvas in a .chart-container. Text, buttons, inputs and tables are already styled, and --owui-background, --owui-surface, --owui-text, --owui-muted, --owui-border and --owui-accent follow light and dark. Leave out height to fit the page. #visualization-root{padding:0} makes it edge to edge. To change it, update its html with the whole new page
    - {"action": "add_node", "node": {"type": "ref", "ref": {"type": "artifact", "id": "..."}, "width": 640, "height": 480}}: show an existing artifact live
    - {"action": "update", "id": "auth", "changes": {"color": "1", "text": "Auth (slow)"}}: a field set to null is removed
    - {"action": "remove", "ids": ["auth"]}: removing a node removes its edges
    - {"action": "clear"}
    - {"action": "layout", "ids": ["auth", "db"], "direction": "TB"}: lay boxes out again automatically, top to bottom (TB) or left to right (LR); leave out ids for the whole canvas. Use this to tidy a canvas instead of setting x and y yourself.
    Node fields: type (text, group, ref, file, html, point; default text; a point is an arrow's free end and needs x and y), text, shape (rectangle, ellipse, pill, diamond, hexagon, parallelogram, cylinder for data stores, speech, cloud, person, sticky, none), color ("1" red, "2" orange, "3" yellow, "4" green, "5" cyan, "6" purple, or a hex color like "#1e90ff"), label (groups, files and HTML), ref ({"type": "task" | "note" | "chat" | "user" | "artifact", "id": ...} on type ref, shown with its live state).
    Leave out x, y, width and height: nodes fit their text, and nodes without a place are laid out as soon as they are saved (refined to their text once the canvas is open). Give x and y only to place a node by other nodes; a node shown as laid_out is already being placed, so leave it, and use the layout action rather than moving nodes to tidy or space them.
    Edge fields: fromNode, toNode, label, color, dashed, fromEnd and toEnd ("none" or "arrow"; toEnd defaults to an arrow), fromSide and toSide (top, right, bottom, left; chosen for you when left out).

    :param method: view, screenshot, create, update or delete
    :param id: The canvas id from an attached canvas, search_canvases or create. Not for create.
    :param title: The canvas title: required for create, renames on update
    :param operations: Element operations for create or update
    :param ids: For screenshot: show only the area these elements take up, close up. For view: also return the html of these HTML nodes
    :param folder: For create: false keeps it out of the chat's folder, though people who can open the folder can still read this chat
    :param open: Open the canvas beside the chat. Create and update open it unless this is false; view opens it only when true
    :return: JSON with the canvas, or what was applied; an image for screenshot
    """
    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})
    lock = None
    try:
        from open_webui.models.canvases import CanvasForm, Canvases
        from open_webui.socket.utils import SOCKET_EVENT_LOCKS
        from open_webui.utils.access_control.canvases import has_canvas_access
        from open_webui.utils.canvases import (
            CANVAS_EXECUTOR,
            CanvasOperationError,
            draw_canvas,
            place_files,
            read_canvas_data,
            read_images,
            resolve_refs,
            view_canvas,
            write_canvas,
        )

        user = await Users.get_user_by_id(__user__.get('id'))
        if not user:
            return JSONCodec.dumps({'error': 'User not found'})

        async def open_beside_chat(canvas_id: str):
            if __event_emitter__:
                await __event_emitter__({'type': 'chat:tab:open', 'data': {'href': f'/canvases/{canvas_id}'}})

        async def write(canvas_id: str) -> tuple:
            placed = await place_files(operations, canvas_id, __request__, user, __metadata__ or {})
            return await write_canvas(canvas_id, placed, user.id)

        if method == 'create':
            if not title or not title.strip():
                return JSONCodec.dumps({'error': 'title is required to create a canvas'})
            folder_id = await _chat_folder_id(__metadata__, user.id) if folder else None
            canvas = await Canvases.insert_new_canvas(user.id, CanvasForm(title=title.strip(), folder_id=folder_id))
            applied = []
            if operations:
                try:
                    canvas, applied = await write(canvas.id)
                except CanvasOperationError as e:
                    await Canvases.delete_canvas_by_id(canvas.id)
                    return JSONCodec.dumps({'error': str(e), 'code': 'invalid_operation'})
            if open is not False:
                await open_beside_chat(canvas.id)
            return JSONCodec.dumps(
                {'status': 'success', 'id': canvas.id, 'title': canvas.title, 'applied': applied}, ensure_ascii=False
            )

        if method in ('view', 'screenshot'):
            # Each user has one canvas in memory at a time.
            user_lock = SOCKET_EVENT_LOCKS.setdefault(('canvas', user.id), asyncio.Lock())
            await user_lock.acquire()
            lock = user_lock
        canvas = await Canvases.get_canvas_by_id(id) if id else None
        if not canvas:
            return JSONCodec.dumps({'error': 'Canvas not found', 'code': 'not_found'})
        permission = 'read' if method in ('view', 'screenshot') else 'write'
        if user.role != 'admin' and not await has_canvas_access(user.id, canvas, permission):
            return JSONCodec.dumps({'error': 'Access denied'})

        if method == 'view':
            if open:
                await open_beside_chat(canvas.id)
            view_key = (__metadata__ or {}).get('chat_id') or f'user:{user.id}'
            return JSONCodec.dumps(await view_canvas(canvas, user, view_key, ids), ensure_ascii=False)

        if method == 'screenshot':
            data = await read_canvas_data(canvas)
            nodes, edges = data['nodes'], data['edges']
            if missing := [id for id in ids or [] if id not in nodes and id not in edges]:
                return JSONCodec.dumps({'error': f'Not on this canvas: {", ".join(missing)}'})
            image = None
            if __event_call__:
                image = await __event_call__(
                    {
                        'type': 'canvas:screenshot',
                        'data': {'id': canvas.id, 'ids': ids, 'session_id': (__metadata__ or {}).get('session_id')},
                    }
                )
            if isinstance(image, str) and image:
                return image

            refs, images = await resolve_refs(nodes, user), await read_images(nodes, user)
            try:
                image = await asyncio.get_running_loop().run_in_executor(
                    CANVAS_EXECUTOR, draw_canvas, nodes, edges, refs, images, ids or None
                )
            except CanvasOperationError as e:
                return JSONCodec.dumps({'error': str(e), 'code': 'invalid_operation'})
            if not image:
                return JSONCodec.dumps({'error': 'The canvas is empty'})
            note = (
                "Drawn from the saved canvas because the user's browser is not showing it, "
                'so fonts and arrow curves differ a little.'
            )
            if any('layout' in node for node in nodes.values()):
                note += (
                    ' Boxes that view shows as laid_out are only placed roughly: opening the canvas fits them to '
                    'their text and lays them out, so do not fix their size or spacing.'
                )
            if any(
                node['type'] == 'html' or node.get('name') or (node.get('ref') or {}).get('type') == 'artifact'
                for node in nodes.values()
            ):
                note += ' HTML nodes, artifacts and file previews are plain boxes here: they only show in an open canvas.'
            return {'image': image, 'note': note}

        if method == 'delete':
            from open_webui.socket.main import close_canvas

            if user.role != 'admin' and canvas.user_id != user.id:
                return JSONCodec.dumps({'error': 'Only the owner can delete a canvas'})
            await Canvases.delete_canvas_by_id(canvas.id)
            await close_canvas(canvas.id)
            return JSONCodec.dumps({'status': 'success', 'id': canvas.id})

        if method == 'update':
            if not operations and not title:
                return JSONCodec.dumps({'error': 'Give operations or a new title'})
            applied = []
            if operations:
                try:
                    canvas, applied = await write(canvas.id)
                except CanvasOperationError as e:
                    return JSONCodec.dumps({'error': str(e), 'code': 'invalid_operation'})
            if title and title.strip():
                canvas = await Canvases.update_canvas_by_id(canvas.id, title=title.strip())
            if open is not False:
                await open_beside_chat(canvas.id)
            return JSONCodec.dumps(
                {'status': 'success', 'id': canvas.id, 'title': canvas.title, 'applied': applied}, ensure_ascii=False
            )

        return JSONCodec.dumps({'error': 'method must be view, screenshot, create, update or delete'})
    except Exception as e:
        log.exception(f'manage_canvas error: {e}')
        return JSONCodec.dumps({'error': str(e), 'code': 'unexpected_error'})
    finally:
        if lock:
            lock.release()


# Artifact tools


async def search_artifacts(
    query: str = '',
    count: int = 10,
    __user__: dict = None,
) -> str:
    """
    Find artifacts (saved pages and small apps) the user can open, by title.

    :param query: Words to match in an artifact's title; empty lists the most recently changed
    :param count: Maximum number of artifacts to return (default: 10)
    :return: JSON list of artifacts with id, title and when they last changed
    """
    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})
    try:
        from open_webui.models.artifacts import Artifacts

        user_id = __user__.get('id')
        group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]
        result = await Artifacts.search_artifacts(
            user_id,
            {'query': query, 'user_id': user_id, 'group_ids': group_ids, 'permission': 'read'},
            limit=max(1, min(count, 50)),
        )
        return JSONCodec.dumps(
            [
                {
                    'id': artifact.id,
                    'title': artifact.title,
                    'url': f'/artifacts/{artifact.id}',
                    'updated_at': artifact.updated_at,
                }
                for artifact in result.items
            ],
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'search_artifacts error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def manage_artifact(
    method: Literal['view', 'create', 'update', 'delete'],
    id: Optional[str] = None,
    title: Optional[str] = None,
    operations: Optional[list[dict]] = None,
    tools: Optional[list[str]] = None,
    state: Optional[dict] = None,
    path: Optional[str] = None,
    commit_message: Optional[str] = None,
    folder: bool = True,
    open: Optional[bool] = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __event_emitter__: callable = None,
) -> str | dict:
    """
    View, create, update or delete an artifact: a saved page or small app (tracker, dashboard, game, tool) the user keeps, shares and opens again.

    Use it when the user wants something to keep using. For a chart or explainer inside the answer, do not.
    create makes a new artifact from title and operations. In a saved chat inside a folder, it goes in that folder and everyone who can open the folder can see it, unless folder is false; otherwise it is private. view returns its files, tools and saved data, or one file's text with path. update applies operations, changes tools or title, or saves data. delete removes it. Every change to the page is kept as a version the user can go back to.
    Operations apply all or none, in order:
    - {"op": "put", "path": "index.html", "content": "<!doctype html>..."}: write a file. With "encoding": "base64" for a binary one.
    - {"op": "put", "source": "/home/user/app/dist"}: copy a folder from the chat's machine; path is where it goes, the top when left out. It replaces what was there. source may also be one machine file, or an uploaded file's /api/v1/files/.../content.
    - {"op": "edit", "path": "index.html", "old_text": "...", "new_text": "..."}: replace text that occurs exactly once. Prefer this to writing a file again.
    - {"op": "delete", "path": "old.js"}: remove a file or folder.
    The page is index.html. It may use other files by relative path, such as "assets/app.js"; build with relative paths too (vite build --base=./).
    The page runs in a sandbox without localStorage, cookies or access to Open WebUI. Scripts get window.openwebui instead:
    - await openwebui.get(key), await openwebui.set(key, value): JSON values saved with the artifact, the same for everyone who opens it; null removes a key. Only people who can edit the artifact can set, so handle a rejected set.
    - openwebui.watch(key, callback): calls back with the value now and whenever it changes, from anyone or from you.
    - await openwebui.call("connector.tool", args): calls one of the artifact's tools as the person viewing, who approves them first; one that changes something asks every time. It rejects when refused or unavailable, so show that. The user's own tasks, events, notes and chats are tools too, such as "builtin.search_tasks".
    - openwebui.context.theme is "light" or "dark", also on <html data-theme>; the openwebui:contextchange event tells of a change. Support both.
    Pages start with Open WebUI's font, text sizes, colors and controls, for light and dark, in a centered column (body margin 0 makes it full width). Plain HTML already fits in: buttons are muted text, type="submit" is the filled one, inputs have no box, aria-pressed="true" marks the active tab, and role="switch" on a checkbox makes a switch. Lay it out however suits the task, flat and compact, without decoration or boxes around everything. Use rem, and var(--owui-X) for colors: background, surface, text, muted, border, track, accent, green, amber or red. Never set font-family or font-weight: text is always the app's font at regular weight. Any style the user asks for comes first.
    When the user wants a widget or something for their Home, also write widget.html: a compact page that shares the saved data and is shown in a tile, while index.html is the full view. The user drags a tile to any size from about 180x148 px up to the full width of 750 px, so lay it out with flex or grid and media queries: show the one thing that matters when it is small and more when there is room, never a scrollbar. It starts with the same font, colors and controls, smaller and with no margin to spare, and sits directly on Home without a border, card or background. Show one thing. A click opens index.html unless it lands on a link, button or input, so use those for anything that can be done in the tile. The user adds it with Add to Home in the artifact's menu.
    tools lists every tool the page calls, such as ["gmail.search_emails"], and replaces the earlier list. Call a tool yourself first to see what it returns. A page with tools can reach only its own files: no CDN, outside image or fetch, so include libraries as files. A page without tools may load scripts from a CDN.
    Start workers from a blob, not a file. Put text from tools or people in the page with textContent, never innerHTML.

    :param method: view, create, update or delete
    :param id: The artifact id from an attached artifact, search_artifacts or create. Not for create.
    :param title: The artifact title: required for create, renames on update
    :param operations: File operations for create or update
    :param tools: The tools the page may call, as connector.tool
    :param state: Data to save for the page, by key; null removes a key. Other keys stay as they are
    :param path: For view: return this file's text
    :param commit_message: A few words on what changed, shown in the history
    :param folder: For create: false keeps it out of the chat's folder, though people who can open the folder can still read this chat
    :param open: Open the artifact beside the chat. Create and update open it unless this is false; view opens it only when true
    :return: JSON with the artifact, or what was saved
    """
    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})
    try:
        from open_webui.models.artifacts import Artifacts
        from open_webui.utils.access_control.artifacts import has_artifact_access
        from open_webui.utils.artifacts import (
            ArtifactOperationError,
            create_artifact,
            delete_artifact,
            read_file,
            set_artifact_state,
            tool_summary,
            update_artifact,
        )

        user = await Users.get_user_by_id(__user__.get('id'))
        if not user:
            return JSONCodec.dumps({'error': 'User not found'})

        async def respond(artifact, opens: bool):
            if opens and __event_emitter__:
                await __event_emitter__({'type': 'chat:tab:open', 'data': {'href': f'/artifacts/{artifact.id}'}})
            return JSONCodec.dumps(
                {
                    'status': 'success',
                    'id': artifact.id,
                    'title': artifact.title,
                    'files': [{'path': file['path'], 'size': file['size']} for file in artifact.data['files']],
                    'tools': [tool_summary(tool) for tool in artifact.data['tools']],
                },
                ensure_ascii=False,
            )

        if method == 'create':
            if not title or not title.strip():
                return JSONCodec.dumps({'error': 'title is required to create an artifact'})
            artifact = await create_artifact(
                __request__,
                user,
                title.strip(),
                operations or [],
                tools,
                metadata=__metadata__,
                folder_id=await _chat_folder_id(__metadata__, user.id) if folder else None,
                commit_message=commit_message,
            )
            if state:
                await set_artifact_state(artifact.id, state)
            return await respond(artifact, open is not False)

        artifact = await Artifacts.get_artifact_by_id(id) if id else None
        if not artifact:
            return JSONCodec.dumps({'error': 'Artifact not found', 'code': 'not_found'})
        permission = 'read' if method == 'view' else 'write'
        if user.role != 'admin' and not await has_artifact_access(user.id, artifact, permission):
            return JSONCodec.dumps({'error': 'Access denied'})

        if method == 'view':
            if path:
                file = next((file for file in artifact.data['files'] if file['path'] == path), None)
                if not file:
                    return JSONCodec.dumps({'error': f'{path} was not found', 'code': 'not_found'})
                try:
                    return (await read_file(file)).decode('utf-8')
                except UnicodeDecodeError:
                    return JSONCodec.dumps({'error': f'{path} is not a text file'})
            viewed = JSONCodec.loads(await respond(artifact, bool(open)))
            return JSONCodec.dumps({**viewed, 'state': artifact.state or {}}, ensure_ascii=False)

        if method == 'update':
            if not operations and not title and tools is None and not state:
                return JSONCodec.dumps({'error': 'Give operations, tools, state or a new title'})
            if operations or title or tools is not None:
                artifact = await update_artifact(
                    __request__,
                    user,
                    artifact,
                    title=title.strip() if title and title.strip() else None,
                    operations=operations,
                    tools=tools,
                    commit_message=commit_message,
                    metadata=__metadata__,
                )
            if state:
                await set_artifact_state(artifact.id, state)
            return await respond(artifact, open is not False)

        if method == 'delete':
            if user.role != 'admin' and artifact.user_id != user.id:
                return JSONCodec.dumps({'error': 'Only the owner can delete an artifact'})
            await delete_artifact(artifact)
            return JSONCodec.dumps({'status': 'success', 'id': artifact.id})

        return JSONCodec.dumps({'error': 'method must be view, create, update or delete'})
    except ArtifactOperationError as e:
        return JSONCodec.dumps({'error': str(e), 'code': 'invalid_operation'})
    except HTTPException as e:
        if e.status_code == 409:
            return JSONCodec.dumps(
                {'error': 'Someone changed it meanwhile. View it and try again.', 'code': 'conflict'}
            )
        return JSONCodec.dumps({'error': str(e.detail)})
    except Exception as e:
        log.exception(f'manage_artifact error: {e}')
        return JSONCodec.dumps({'error': str(e), 'code': 'unexpected_error'})


# Chats tools


async def search_users(
    query: str,
    count: int = 5,
    __user__: dict = None,
) -> str:
    """
    Search users by name or email, including to resolve @mentions. To mention a user,
    copy their exact mention token into your reply. Only users with chat access are notified.

    :param query: Name or email to search for
    :param count: Maximum results to return (default: 5, maximum: 20)
    :return: JSON list of users with id, name, email, and mention token
    """
    if not __user__ or __user__.get('role') not in {'user', 'admin'}:
        return JSONCodec.dumps({'error': 'Verified user context required'})

    try:
        result = await Users.get_users(
            filter={'query': query, 'roles': ['user', 'admin'], 'archived': False},
            sort={'order_by': 'name', 'direction': 'asc'},
            limit=max(1, min(count, 20)),
        )
        return JSONCodec.dumps(
            [
                {'id': user.id, 'name': user.name, 'email': user.email, 'mention': f'<@U:{user.id}>'}
                for user in result['users']
            ],
            ensure_ascii=False,
        )
    except Exception:
        log.exception('search_users failed')
        return JSONCodec.dumps({'error': 'Could not search users'})


async def search_chats(
    query: str = '',
    count: int = 5,
    start_timestamp: Optional[int] = None,
    end_timestamp: Optional[int] = None,
    __request__: Request = None,
    __user__: dict = None,
    __chat_id__: str = None,
) -> str:
    """
    Search the user's previous chat conversations by title and message content,
    excluding the current chat. Helpful for finding details from earlier
    conversations when they are not already visible in the current context.
    Exact phrase matches are preferred, and descriptive keyword queries are
    supported.

    :param query: Phrase or keywords; empty lists recent chats
    :param count: Maximum number of results to return (default: 5)
    :param start_timestamp: Only include chats updated after this Unix timestamp (seconds)
    :param end_timestamp: Only include chats updated before this Unix timestamp (seconds)
    :return: JSON with matching chats containing id, title, updated_at, and content snippet
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        query = query[:500]
        user_id = __user__.get('id')

        where = await get_chat_search_condition(UserModel(**__user__), getattr(__request__.state, 'metadata', None))
        if start_timestamp:
            where = and_(where, Chat.updated_at >= start_timestamp)
        if end_timestamp:
            where = and_(where, Chat.updated_at <= end_timestamp)

        chats = await Chats.get_chats_by_user_id_and_search_text(
            user_id=user_id,
            search_text=query,
            include_archived=False,
            skip=0,
            limit=count * 3,  # Fetch more for filtering
            where=where,
        )

        matched = []
        for chat in chats:
            # Skip the current chat to avoid showing it in search results
            if __chat_id__ and chat.id == __chat_id__:
                continue

            matched.append(chat)
            if len(matched) >= count:
                break

        snippets = await Chats.get_chat_search_snippets([chat.id for chat in matched], user_id, query)
        lower_query = chat_search_content_query(query)
        needles = list(dict.fromkeys([lower_query, *chat_search_terms(lower_query)])) if lower_query else []
        results = []
        for chat in matched:
            snippet = snippets.get(chat.id) or ''
            title = chat.title or ''
            if not snippet and any(needle in title.lower() for needle in needles):
                snippet = f'Title match: {title}'

            results.append(
                {
                    'id': chat.id,
                    'title': chat.title,
                    'snippet': snippet,
                    'updated_at': chat.updated_at,
                }
            )

        return JSONCodec.dumps(results, ensure_ascii=False)
    except Exception as e:
        log.exception(f'search_chats error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def view_chat(
    chat_id: str,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Get the full conversation history of a chat by its ID after a relevant
    previous chat has been identified.

    :param chat_id: The ID of the chat to retrieve
    :return: JSON with the chat's id, title, and messages
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        user_id = __user__.get('id')

        chat = await Chats.get_chat_by_id_and_user_id(
            chat_id,
            user_id,
            where=await get_chat_search_condition(UserModel(**__user__), getattr(__request__.state, 'metadata', None)),
        )
        if not chat:
            return JSONCodec.dumps({'error': 'Chat not found or access denied'})

        # Extract messages from history
        messages = []
        history = chat.chat.get('history', {})
        msg_dict = history.get('messages', {})

        # Follow parent links from currentId; conversations have family trees too.
        current_id = history.get('currentId')
        visited = set()

        while current_id and current_id not in visited:
            visited.add(current_id)
            msg = msg_dict.get(current_id)
            if msg:
                messages.append(
                    {
                        'role': msg.get('role', ''),
                        'content': msg.get('content', ''),
                    }
                )
            current_id = msg.get('parentId') if msg else None

        truncation = {}
        max_chars = await Config.get('chats.view_max_chars')
        if max_chars and sum(len(str(message['content'] or '')) for message in messages) > max_chars:
            remaining_chars = max_chars
            kept_messages = []
            for message in messages:
                if remaining_chars <= 0:
                    break
                content = str(message['content'] or '')[:remaining_chars]
                kept_messages.append({**message, 'content': content})
                remaining_chars -= len(content)
            truncation = {
                'truncated': True,
                'total_messages': len(messages),
                'returned_messages': len(kept_messages),
            }
            messages = kept_messages

        # Reverse to get chronological order
        messages.reverse()

        return JSONCodec.dumps(
            {
                'id': chat.id,
                'title': chat.title,
                'messages': messages,
                'updated_at': chat.updated_at,
                'created_at': chat.created_at,
                **truncation,
            },
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'view_chat error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Sub-agent tool


async def delegate_task(
    task: str,
    title: str = '',
    context: str = '',
    file_ids: list[str] | None = None,
    background: bool = True,
    model_id: str | None = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __chat_id__: str = None,
    __message_id__: str = None,
) -> str:
    """
    Delegate focused work to a parallel subagent using the current tools. Do not redo that work yourself; answer once
    its report is in.

    :param task: The specific task for the subagent to complete
    :param title: A short name for the task, 3 to 6 words
    :param context: Relevant context, decisions, or file paths for the task
    :param file_ids: Attached file IDs the subagent needs. Use this for images or files;
        do not put file IDs only in context.
    :param background: Return immediately; the report comes back to this chat by itself.
        Set to false only when this reply cannot go on without the result
    :param model_id: ID of an available subagent model. Omit to use the current model
    :return: The subagent's result, or a dispatch handle when it runs in the background
    """
    if __request__ is None:
        return 'Error: request context not available.'
    if getattr(__request__.state, 'internal', False) is True:
        return 'Error: subagents cannot delegate recursively.'

    from open_webui.utils.subagents import delegate

    return await delegate(
        task,
        context,
        title=title,
        file_ids=file_ids,
        background=background,
        model_id=model_id,
        request=__request__,
        user_data=__user__ or {},
        metadata=__metadata__ or {},
        parent_chat_id=__chat_id__ or '',
        parent_message_id=__message_id__,
    )


async def send_message(
    chat_id: str,
    message: str,
    __request__: Request = None,
    __user__: dict = None,
    __chat_id__: str = None,
) -> str:
    """
    Send a message to another of the user's chats, a subagent or the lead agent. It reads the message between tool
    calls if it is working and wakes up if it is idle. A message you receive shows the chat it is from. Answer it only
    if it asks for something; never send thanks or acknowledgements. To answer a message, call this with the chat it
    is from; a plain reply stays in this chat.

    :param chat_id: The ID of the chat
    :param message: The message. The other chat cannot see this one, so include what it needs
    :return: Whether the message was sent
    """
    from open_webui.utils.automations import _resolve_model_defaults
    from open_webui.utils.subagents import insert_internal_message
    from open_webui.utils.tool_approval import build_tool_approval_resume_payload

    user = UserModel(**__user__)
    chat = await Chats.get_chat_by_id_and_user_id(chat_id, user.id)
    if not chat or chat_id == __chat_id__:
        return 'Error: chat not found.'
    if await ChatMessages.get_chat_ids_with_pending_approval([chat_id]):
        return 'Error: that chat is waiting for the user.'

    try:
        settings = await build_tool_approval_resume_payload(chat_id, chat.current_message_id, chat=chat)
        defaults = await _resolve_model_defaults(__request__.app, settings['model'])
        ui = ((await Users.get_user_by_id(user.id)).settings or UserSettings()).ui or {}
        settings['params'] = {**(ui.get('params') or {}), **(chat.chat.get('params') or {})}
        title = (await Chats.get_chat_title_by_id(__chat_id__) or '').replace('"', "'")
        await insert_internal_message(
            __request__,
            user,
            chat_id,
            chat.current_message_id,
            f'<message from="{__chat_id__}" title="{title}">\n{message.strip()}\n</message>',
            {'type': 'message'},
            {
                **settings,
                **defaults,
                'model_id': settings['model'],
                'machine_id': machine_id_of(chat.chat) or defaults.get('machine_id'),
                'chat_context': {key: settings[key] for key in ('messages', 'params', 'chat_variables')},
            },
        )
    except HTTPException as exc:
        return f'Error: {exc.detail}'
    return 'Sent.'


async def timer(
    prompt: str,
    at: str,
    cancel_on: list[Literal['chat.read', 'chat.user_message']] | None = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __chat_id__: str = None,
    __message_id__: str = None,
) -> str:
    """
    Set a one-shot timer for this chat.

    :param prompt: The prompt to send back into this chat when the timer fires
    :param at: Relative time like 10s, 5m, 1h, 2d, or a timezone-aware RFC 3339 timestamp
    :param cancel_on: Optional events that cancel the timer before it fires
    :return: JSON status with the scheduled time, or an error string
    """
    if __request__ is None:
        return 'Error: request context not available.'
    if getattr(__request__.state, 'internal', False) is True:
        return 'Error: timers cannot be set from internal chats.'

    from open_webui.utils.timers import create_timer

    return await create_timer(
        prompt=prompt,
        at=at,
        cancel_on=cancel_on,
        request=__request__,
        user_data=__user__ or {},
        metadata=__metadata__ or {},
        parent_chat_id=__chat_id__ or '',
        parent_message_id=__message_id__,
    )


# Channels tools


async def search_channels(
    query: str,
    count: int = 5,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search channels by name and description to find accessible team spaces.

    :param query: The search query to find matching channels
    :param count: Maximum number of results to return (default: 5)
    :return: JSON with matching channels containing id, name, description, and type
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        user_id = __user__.get('id')

        # Get all channels the user has access to
        all_channels = await Channels.get_channels_by_user_id(user_id)

        # Filter by query
        lower_query = query.lower()
        matching_channels = []

        for channel in all_channels:
            name_match = lower_query in channel.name.lower() if channel.name else False
            desc_match = lower_query in (channel.description or '').lower()

            if name_match or desc_match:
                matching_channels.append(
                    {
                        'id': channel.id,
                        'name': channel.name,
                        'description': channel.description or '',
                        'type': channel.type or 'public',
                    }
                )

            if len(matching_channels) >= count:
                break

        return JSONCodec.dumps(matching_channels, ensure_ascii=False)
    except Exception as e:
        log.exception(f'search_channels error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def search_channel_messages(
    query: str,
    count: int = 10,
    start_timestamp: Optional[int] = None,
    end_timestamp: Optional[int] = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search messages in channels the user is a member of, including thread replies.
    Helpful for finding prior team/channel discussion.

    :param query: Exact text to find, so use one distinctive word
    :param count: Maximum number of results to return (default: 10)
    :param start_timestamp: Only include messages created after this Unix timestamp (seconds)
    :param end_timestamp: Only include messages created before this Unix timestamp (seconds)
    :return: JSON with matching messages containing channel info, message content, and thread context
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        user_id = __user__.get('id')

        # Get all channels the user has access to
        user_channels = await Channels.get_channels_by_user_id(user_id)
        channel_ids = [c.id for c in user_channels]
        channel_map = {c.id: c for c in user_channels}

        if not channel_ids:
            return JSONCodec.dumps([])

        # Convert timestamps to nanoseconds (Message.created_at is in nanoseconds)
        start_ts = start_timestamp * 1_000_000_000 if start_timestamp else None
        end_ts = end_timestamp * 1_000_000_000 if end_timestamp else None

        # Search messages using the model method
        matching_messages = await Messages.search_messages_by_channel_ids(
            channel_ids=channel_ids,
            query=query,
            start_timestamp=start_ts,
            end_timestamp=end_ts,
            limit=count,
        )

        results = []
        for msg in matching_messages:
            channel = channel_map.get(msg.channel_id)

            # Extract snippet around the match
            content = msg.content or ''
            lower_query = query.lower()
            idx = content.lower().find(lower_query)
            if idx != -1:
                start = max(0, idx - 50)
                end = min(len(content), idx + len(query) + 100)
                snippet = ('...' if start > 0 else '') + content[start:end] + ('...' if end < len(content) else '')
            else:
                snippet = content[:150] + ('...' if len(content) > 150 else '')

            results.append(
                {
                    'channel_id': msg.channel_id,
                    'channel_name': channel.name if channel else 'Unknown',
                    'message_id': msg.id,
                    'content_snippet': snippet,
                    'is_thread_reply': msg.parent_id is not None,
                    'parent_id': msg.parent_id,
                    'created_at': msg.created_at,
                }
            )

        return JSONCodec.dumps(results, ensure_ascii=False)
    except Exception as e:
        log.exception(f'search_channel_messages error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def view_channel_message(
    message_id: str,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Get the full content of a channel message by its ID. A thread's first message comes with all its replies.

    :param message_id: The ID of the message to retrieve
    :return: JSON with the message content, channel info, and thread replies in chronological order if any
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        user_id = __user__.get('id')

        message = await Messages.get_message_by_id(message_id)

        if not message:
            return JSONCodec.dumps({'error': 'Message not found'})

        # Verify user has access to the channel
        channel = await Channels.get_channel_by_id(message.channel_id)
        if not channel:
            return JSONCodec.dumps({'error': 'Channel not found'})

        # Check if user has access to the channel
        user_channels = await Channels.get_channels_by_user_id(user_id)
        channel_ids = [c.id for c in user_channels]

        if message.channel_id not in channel_ids:
            return JSONCodec.dumps({'error': 'Access denied'})

        # Build response with thread information
        result = {
            'id': message.id,
            'channel_id': message.channel_id,
            'channel_name': channel.name,
            'content': message.content,
            'user_id': message.user_id,
            'is_thread_reply': message.parent_id is not None,
            'parent_id': message.parent_id,
            'reply_count': message.reply_count,
            'created_at': message.created_at,
            'updated_at': message.updated_at,
        }

        # Include user info if available
        if message.user:
            result['user_name'] = message.user.name

        if message.reply_count:
            # Reverse the replies into chronological order; spoilers go at the end.
            result['replies'] = [
                {
                    'id': reply.id,
                    'content': reply.content,
                    'user_id': reply.user_id,
                    'user_name': reply.user.name if reply.user else None,
                    'reply_to_id': reply.reply_to_id,
                    'created_at': reply.created_at,
                }
                for reply in reversed(await Messages.get_thread_replies_by_message_id(message.id))
            ]

        return JSONCodec.dumps(result, ensure_ascii=False)
    except Exception as e:
        log.exception(f'view_channel_message error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def search_knowledge_bases(
    query: str = '',
    count: int = 5,
    skip: int = 0,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search the user's accessible knowledge bases by name and description to find
    a relevant internal source. An empty query lists them all.

    :param query: The search query to find matching knowledge bases; empty lists all
    :param count: Maximum number of results to return (default: 5)
    :param skip: Number of results to skip for pagination (default: 0)
    :return: JSON with matching KBs containing id, name, description, and file_count
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.knowledge import Knowledges

        user_id = __user__.get('id')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]

        result = await Knowledges.search_knowledge_bases(
            user_id,
            filter={
                'query': query,
                'user_id': user_id,
                'group_ids': user_group_ids,
            },
            skip=skip,
            limit=count,
        )

        knowledge_bases = []
        for knowledge_base in result.items:
            knowledge_bases.append(
                {
                    'id': knowledge_base.id,
                    'name': knowledge_base.name,
                    'description': knowledge_base.description or '',
                    'file_count': knowledge_base.file_count,
                    'updated_at': knowledge_base.updated_at,
                }
            )

        return JSONCodec.dumps(knowledge_bases, ensure_ascii=False)
    except Exception as e:
        log.exception(f'search_knowledge_bases error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def search_knowledge_files(
    query: str = '',
    knowledge_id: Optional[str] = None,
    count: int = 5,
    skip: int = 0,
    __request__: Request = None,
    __user__: dict = None,
    __model_knowledge__: Optional[list[dict]] = None,
) -> str:
    """
    Search files by filename across knowledge bases the user has access to.
    When the model has attached knowledge, searches only within attached KBs and files.
    Helpful when looking for a specific document or file name.

    :param query: Part of a filename; empty lists all files
    :param knowledge_id: Optional KB id to limit search to a specific knowledge base
    :param count: Maximum number of results to return (default: 5)
    :param skip: Number of results to skip for pagination (default: 0)
    :return: JSON with matching files containing id, filename, and updated_at
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.access_grants import AccessGrants
        from open_webui.models.files import Files
        from open_webui.models.knowledge import Knowledges

        user_id = __user__.get('id')
        user_role = __user__.get('role', 'user')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]

        # When model has attached knowledge, scope to attached KBs/files only
        if __model_knowledge__:
            attached_kb_ids = set()
            attached_file_ids = set()

            for item in __model_knowledge__:
                item_type = item.get('type')
                item_id = item.get('id')
                if item_type == 'collection':
                    attached_kb_ids.add(item_id)
                elif item_type == 'file':
                    attached_file_ids.add(item_id)

            # If knowledge_id specified, verify it's in the attached set
            if knowledge_id:
                if knowledge_id not in attached_kb_ids:
                    return JSONCodec.dumps({'error': f'Knowledge base {knowledge_id} is not attached to this model'})
                attached_kb_ids = {knowledge_id}

            all_files = []

            # Search within attached KBs
            for kb_id in attached_kb_ids:
                knowledge = await Knowledges.get_knowledge_by_id(kb_id)
                if not knowledge:
                    continue

                if not (
                    user_role == 'admin'
                    or knowledge.user_id == user_id
                    or await AccessGrants.has_access(
                        user_id=user_id,
                        resource_type='knowledge',
                        resource_id=knowledge.id,
                        permission='read',
                        user_group_ids=set(user_group_ids),
                    )
                ):
                    continue

                result = await Knowledges.search_files_by_id(
                    knowledge_id=kb_id,
                    user_id=user_id,
                    filter={'query': query},
                    skip=0,
                    limit=count + skip,
                )

                for file in result.items:
                    all_files.append(
                        {
                            'id': file.id,
                            'filename': file.filename,
                            'knowledge_id': knowledge.id,
                            'knowledge_name': knowledge.name,
                            'updated_at': file.updated_at,
                        }
                    )

            # Search within directly attached files (filename match)
            if not knowledge_id and attached_file_ids:
                query_lower = query.lower() if query else ''
                for file_id in attached_file_ids:
                    file = await Files.get_file_by_id(file_id)
                    if file and (not query_lower or query_lower in file.filename.lower()):
                        all_files.append(
                            {
                                'id': file.id,
                                'filename': file.filename,
                                'updated_at': file.updated_at,
                            }
                        )

            # Apply pagination across combined results
            all_files = all_files[skip : skip + count]
            return JSONCodec.dumps(all_files, ensure_ascii=False)

        # No attached knowledge - search all accessible KBs
        if knowledge_id:
            # search_files_by_id does not enforce knowledge_id ownership; mirror the attached-KB check above.
            knowledge = await Knowledges.get_knowledge_by_id(knowledge_id)
            if not knowledge or not (
                user_role == 'admin'
                or knowledge.user_id == user_id
                or await AccessGrants.has_access(
                    user_id=user_id,
                    resource_type='knowledge',
                    resource_id=knowledge.id,
                    permission='read',
                    user_group_ids=set(user_group_ids),
                )
            ):
                return JSONCodec.dumps({'error': f'Access denied to knowledge base {knowledge_id}'})

            result = await Knowledges.search_files_by_id(
                knowledge_id=knowledge_id,
                user_id=user_id,
                filter={'query': query},
                skip=skip,
                limit=count,
            )
        else:
            result = await Knowledges.search_knowledge_files(
                filter={
                    'query': query,
                    'user_id': user_id,
                    'group_ids': user_group_ids,
                },
                skip=skip,
                limit=count,
            )

        files = []
        for file in result.items:
            file_info = {
                'id': file.id,
                'filename': file.filename,
                'updated_at': file.updated_at,
            }
            if hasattr(file, 'collection') and file.collection:
                file_info['knowledge_id'] = file.collection.get('id', '')
                file_info['knowledge_name'] = file.collection.get('name', '')
            files.append(file_info)

        return JSONCodec.dumps(files, ensure_ascii=False)
    except Exception as e:
        log.exception(f'search_knowledge_files error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def _get_accessible_chat_files(
    files: Optional[list[dict]],
    user: dict,
    file_id: Optional[str] = None,
) -> list[tuple[dict, object]]:
    from open_webui.models.files import Files

    accessible = []
    seen = set()

    for item in files or []:
        if not isinstance(item, dict) or item.get('type', 'file') != 'file':
            continue
        fid = item.get('id') or item.get('url') or ''
        if (
            not isinstance(fid, str)
            or not fid
            or fid in seen
            or fid.startswith(('http://', 'https://', 'data:'))
            or (file_id and fid != file_id)
        ):
            continue
        normalized = {**item, 'id': fid, 'type': 'file'}
        if 'name' not in normalized and item.get('filename'):
            normalized['name'] = item.get('filename')
        seen.add(fid)

        file = await Files.get_file_by_id(fid)
        if file and await _has_read_access_to_file(file, user):
            accessible.append((normalized, file))

    return accessible


def _grep_file_models(
    files_to_search: list,
    pattern: str,
    case_insensitive: bool = False,
    count_only: bool = False,
) -> str:
    from open_webui.tools.knowledge_fs import build_matcher

    matches, err = build_matcher(pattern, case_insensitive)
    if err:
        return JSONCodec.dumps({'error': err})

    results = []
    total_matches = 0
    counts = []

    for file in files_to_search:
        content = ''
        if file.data:
            content = file.data.get('content', '')
        if not content:
            continue

        lines = content.split('\n')
        file_matches = 0

        for i, line in enumerate(lines, 1):
            if matches(line):
                file_matches += 1
                total_matches += 1
                if not count_only and len(results) < KNOWLEDGE_GREP_MAX_MATCHES:
                    results.append(f'{file.id}  {file.filename}:{i}: {line}')

        if file_matches > 0 and count_only:
            counts.append(f'{file.id}  {file.filename}: {file_matches}')

    if count_only:
        if not counts:
            return f'No matches for "{pattern}"'
        return '\n'.join(counts) + f'\n[{total_matches} total matches]'

    if not results:
        return f'No matches for "{pattern}"'

    output = '\n'.join(results)
    if total_matches > KNOWLEDGE_GREP_MAX_MATCHES:
        output += f'\n[{KNOWLEDGE_GREP_MAX_MATCHES} of {total_matches} matches shown — use file_id to narrow]'
    return output


async def list_chat_files(
    __request__: Request = None,
    __user__: dict = None,
    __files__: list[dict] = None,
) -> str:
    """
    List files attached to the current chat.

    :return: JSON with attached chat files containing id, filename, content type, size, and updated time when available
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        files = []
        for item, file in await _get_accessible_chat_files(__files__, __user__):
            file_info = {
                'id': file.id,
                'filename': file.filename,
                'name': item.get('name') or file.filename,
                'type': item.get('type', 'file'),
                'updated_at': file.updated_at,
            }
            content_type = item.get('content_type') or (file.meta or {}).get('content_type')
            size = item.get('size') or (file.meta or {}).get('size')
            if content_type:
                file_info['content_type'] = content_type
            if size:
                file_info['size'] = size
            files.append(file_info)

        return JSONCodec.dumps(files, ensure_ascii=False)
    except Exception as e:
        log.exception(f'list_chat_files error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def grep_chat_files(
    pattern: str,
    file_id: Optional[str] = None,
    case_insensitive: bool = False,
    count_only: bool = False,
    __request__: Request = None,
    __user__: dict = None,
    __files__: list[dict] = None,
) -> str:
    """
    Search exact text across files attached to the current chat.
    Pass file_id from the attached_files block to search one file.
    Auto-detected regex uses RE2 syntax; no lookarounds/backreferences, and shorthand classes are ASCII-only.

    :param pattern: The text pattern to search for
    :param file_id: Optional attached file ID to search within a single file
    :param case_insensitive: If true, ignore case when matching
    :param count_only: If true, return only match counts per file
    :return: Matching lines with file IDs, filenames, and line numbers
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    if not pattern or not pattern.strip():
        return JSONCodec.dumps({'error': 'Pattern is required'})

    if isinstance(file_id, str) and file_id.lower() in ('none', 'null', ''):
        file_id = None

    try:
        attached_ids = set()
        for item in __files__ or []:
            if not isinstance(item, dict) or item.get('type', 'file') != 'file':
                continue
            fid = item.get('id') or item.get('url')
            if isinstance(fid, str) and fid and not fid.startswith(('http://', 'https://', 'data:')):
                attached_ids.add(fid)

        if not attached_ids:
            return JSONCodec.dumps({'error': 'No files are attached to this chat'})
        if file_id and file_id not in attached_ids:
            return JSONCodec.dumps({'error': 'File not found'})

        files_to_search = [file for _, file in await _get_accessible_chat_files(__files__, __user__, file_id)]
        if not files_to_search:
            return JSONCodec.dumps({'error': 'No accessible files found'})

        return await asyncio.to_thread(_grep_file_models, files_to_search, pattern, case_insensitive, count_only)
    except Exception as e:
        log.exception(f'grep_chat_files error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def query_chat_files(
    query: str,
    file_id: Optional[str] = None,
    count: Optional[int] = None,
    __request__: Request = None,
    __user__: dict = None,
    __files__: list[dict] = None,
) -> str:
    """
    Search files attached to the current chat using semantic/vector search.
    Pass file_id from the attached_files block to search one file, or omit it to search all attached chat files.

    :param query: The search query to find semantically relevant content
    :param file_id: Optional attached file ID to search within a single file
    :param count: Maximum number of results to return, capped by the server RAG top k
    :return: JSON with relevant chunks containing content, source filename, and relevance score
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    if isinstance(file_id, str) and file_id.lower() in ('none', 'null', ''):
        file_id = None
    if isinstance(count, str):
        if count.lower() in ('none', 'null', ''):
            count = None
        else:
            try:
                count = int(count)
            except ValueError:
                count = None

    try:
        from open_webui.retrieval.utils import get_sources_from_items

        attached_ids = set()
        for item in __files__ or []:
            if not isinstance(item, dict) or item.get('type', 'file') != 'file':
                continue
            fid = item.get('id') or item.get('url')
            if isinstance(fid, str) and fid and not fid.startswith(('http://', 'https://', 'data:')):
                attached_ids.add(fid)

        if not attached_ids:
            return JSONCodec.dumps({'error': 'No files are attached to this chat'})
        if file_id and file_id not in attached_ids:
            return JSONCodec.dumps({'error': 'File not found'})

        accessible = await _get_accessible_chat_files(__files__, __user__, file_id)
        if not accessible:
            return JSONCodec.dumps({'error': 'No accessible files found'})

        file_items = [{**item} for item, _ in accessible]
        rag_config = await Config.get_many(
            'rag.top_k',
            'rag.top_k_reranker',
            'rag.relevance_threshold',
            'rag.hybrid_bm25_weight',
            'rag.enable_hybrid_search',
            'rag.full_context',
        )
        top_k = rag_config.get('rag.top_k') or 5
        count = top_k if count is None else max(1, min(count, top_k))
        full_context = all(item.get('context') == 'full' for item in file_items) or rag_config.get('rag.full_context')

        embedding_function = getattr(__request__.app.state, 'EMBEDDING_FUNCTION', None)
        if not embedding_function and not full_context:
            return JSONCodec.dumps({'error': 'Embedding function not configured'})

        user_model = UserModel(**__user__)
        sources = await get_sources_from_items(
            request=__request__,
            items=file_items,
            queries=[query],
            embedding_function=(
                lambda queries, prefix: (
                    embedding_function(queries, prefix=prefix, user=user_model) if embedding_function else None
                )
            ),
            k=count,
            reranking_function=await get_app_reranking_function(__request__.app, user_model),
            k_reranker=rag_config.get('rag.top_k_reranker'),
            r=rag_config.get('rag.relevance_threshold'),
            hybrid_bm25_weight=rag_config.get('rag.hybrid_bm25_weight'),
            hybrid_search=rag_config.get('rag.enable_hybrid_search'),
            full_context=full_context,
            user=user_model,
        )

        chunks = []
        for source in sources or []:
            documents = source.get('document') or []
            metadatas = source.get('metadata') or []
            distances = source.get('distances') or []
            source_info = source.get('source') or {}

            for idx, doc in enumerate(documents):
                metadata = metadatas[idx] if idx < len(metadatas) and isinstance(metadatas[idx], dict) else {}
                chunk = {
                    **filter_source_metadata(metadata),
                    'content': doc,
                    'source': metadata.get('source', metadata.get('name', source_info.get('name', 'Unknown'))),
                    'file_id': metadata.get('file_id', source_info.get('id', '')),
                }
                if idx < len(distances):
                    chunk['distance'] = distances[idx]
                chunks.append(chunk)

        return JSONCodec.dumps(chunks[:count], ensure_ascii=False)
    except Exception as e:
        log.exception(f'query_chat_files error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def grep_knowledge_files(
    pattern: str,
    file_id: Optional[str] = None,
    case_insensitive: bool = False,
    count_only: bool = False,
    __request__: Request = None,
    __user__: dict = None,
    __model_knowledge__: Optional[list[dict]] = None,
) -> str:
    """
    Search for exact text across knowledge files. Returns matching lines with line numbers.
    Unlike query_knowledge_files (semantic/vector search), this performs exact string matching.
    Automatically detects regex patterns (e.g. "error|warn", "version \\d+").
    Regex uses RE2 syntax; no lookarounds/backreferences, and shorthand character classes are ASCII-only.
    Helpful for literal strings, identifiers, error messages, or regex-style searches.

    :param pattern: The text pattern to search for (regex auto-detected)
    :param file_id: Optional file ID to search within a single file only
    :param case_insensitive: If true, ignore case when matching (default: false)
    :param count_only: If true, return only match counts per file (default: false)
    :return: Matching lines with file IDs, filenames, and line numbers
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    if not pattern or not pattern.strip():
        return JSONCodec.dumps({'error': 'Pattern is required'})

    try:
        from open_webui.models.files import Files
        from open_webui.models.knowledge import Knowledges

        user_id = __user__.get('id')
        user_role = __user__.get('role', 'user')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]

        # Collect files to search
        files_to_search = []

        if file_id:
            # Single file mode — verify access
            file = await Files.get_file_by_id(file_id)
            if file:
                if not await _has_read_access_to_file(file, __user__, __model_knowledge__):
                    return JSONCodec.dumps({'error': 'File not found'})
                files_to_search.append(file)
        elif __model_knowledge__:
            # Scoped to model's attached knowledge
            from open_webui.models.access_grants import AccessGrants

            seen_ids = set()
            for item in __model_knowledge__:
                item_type = item.get('type')
                item_id = item.get('id')
                if item_type == 'file' and item_id not in seen_ids:
                    file = await Files.get_file_by_id(item_id)
                    if file:
                        files_to_search.append(file)
                        seen_ids.add(item_id)
                elif item_type == 'collection':
                    knowledge = await Knowledges.get_knowledge_by_id(item_id)
                    if not knowledge:
                        continue
                    # Verify user can access this KB
                    if not (
                        user_role == 'admin'
                        or knowledge.user_id == user_id
                        or await AccessGrants.has_access(
                            user_id=user_id,
                            resource_type='knowledge',
                            resource_id=knowledge.id,
                            permission='read',
                            user_group_ids=set(user_group_ids),
                        )
                    ):
                        continue
                    kb_files = await Knowledges.get_files_by_id(item_id)
                    if kb_files:
                        for f in kb_files:
                            if f.id not in seen_ids:
                                files_to_search.append(f)
                                seen_ids.add(f.id)
        else:
            # All accessible knowledge bases — search_knowledge_bases with an empty query
            result = await Knowledges.search_knowledge_bases(
                user_id,
                filter={
                    'query': '',
                    'user_id': user_id,
                    'group_ids': user_group_ids,
                },
                skip=0,
                limit=200,
            )
            seen_ids = set()
            for kb in result.items:
                file_ids = []
                # Get files attached to this KB
                files_from_kb = await Knowledges.get_files_by_id(kb.id)
                if files_from_kb:
                    file_ids = [f.id for f in files_from_kb]
                for fid in file_ids:
                    if fid not in seen_ids:
                        file = await Files.get_file_by_id(fid)
                        if file:
                            files_to_search.append(file)
                            seen_ids.add(fid)

        if not files_to_search:
            return JSONCodec.dumps({'error': 'No accessible files found'})

        return await asyncio.to_thread(_grep_file_models, files_to_search, pattern, case_insensitive, count_only)

    except Exception as e:
        log.exception(f'grep_knowledge_files error: {e}')
        return JSONCodec.dumps({'error': str(e)})


def _fit_json_budget(low: int, high: int, limit: int, render: Callable[[int], str]) -> str:
    """Return the largest render(size) in low..high within limit, or render(low)."""
    best: str | None = None
    while low < high:
        mid = (low + high + 1) // 2
        candidate = render(mid)
        if len(candidate) <= limit:
            best = candidate
            low = mid
        else:
            high = mid - 1
    return best if best is not None else render(low)


async def _view_file_content(
    file: Any,
    offset: int,
    max_chars: int,
    line_numbers: bool,
    start_line: int | None,
    end_line: int | None,
    knowledge_info: dict | None = None,
) -> str:
    content = file.data.get('content', '') if file.data else ''
    # Budget serialized JSON against tools.output_max_chars so middleware never truncates it.
    output_max_chars = await Config.get('tools.output_max_chars')
    base_result = {
        'id': file.id,
        'filename': file.filename,
        'updated_at': file.updated_at,
        'created_at': file.created_at,
    }
    if knowledge_info:
        base_result['knowledge_id'] = knowledge_info['id']
        base_result['knowledge_name'] = knowledge_info['name']

    # Line-based addressing (overrides char-based offset/max_chars)
    if start_line is not None or end_line is not None:
        all_lines = content.split('\n')
        total_lines = len(all_lines)
        start_index = max(1, int(start_line or 1)) - 1  # 1-indexed to 0-indexed
        requested_end = min(total_lines, int(end_line) if end_line else start_index + 100)
        line_limit = min(VIEW_FILE_MAX_CHARS, output_max_chars) if output_max_chars else VIEW_FILE_MAX_CHARS
        numbered_lines = []
        used_chars = 0
        clipped = False
        for line_index in range(start_index, requested_end):
            numbered_line = f'{line_index + 1}: {all_lines[line_index]}'
            if used_chars + len(numbered_line) > line_limit:
                if not numbered_lines:
                    numbered_lines = [numbered_line[:line_limit]]
                    clipped = True
                break
            numbered_lines.append(numbered_line)
            used_chars += len(numbered_line) + 1
        end_index = start_index + len(numbered_lines) if numbered_lines else requested_end

        def render_lines(sliced: str, line_end: int, is_clipped: bool = False) -> str:
            result = {
                **base_result,
                'content': sliced,
                'total_lines': total_lines,
                'showing_lines': f'{start_index + 1}-{line_end}',
            }
            if line_end < total_lines or is_clipped:
                result['truncated'] = True
            if line_end < total_lines:
                result['next_start_line'] = line_end + 1
            return JSONCodec.dumps(result, ensure_ascii=False)

        serialized = render_lines('\n'.join(numbered_lines), end_index, clipped)
        if not output_max_chars or len(serialized) <= output_max_chars or not numbered_lines:
            return serialized

        if len(numbered_lines) > 1:
            fitted = _fit_json_budget(
                1,
                len(numbered_lines) - 1,
                output_max_chars,
                lambda line_count: render_lines('\n'.join(numbered_lines[:line_count]), start_index + line_count),
            )
            if len(fitted) <= output_max_chars:
                return fitted

        first_line = numbered_lines[0]
        return _fit_json_budget(
            0,
            len(first_line) - 1,
            output_max_chars,
            lambda char_count: render_lines(first_line[:char_count], start_index + 1, is_clipped=True),
        )

    total_chars = len(content)
    char_limit = min(max_chars, max(total_chars - offset, 0))
    if output_max_chars:
        char_limit = min(char_limit, output_max_chars)
    start_line_number = content[:offset].count('\n') + 1 if line_numbers else 1

    def render_chars(char_count: int) -> str:
        raw_slice = content[offset : offset + char_count]
        returned_chars = len(raw_slice)
        is_truncated = (offset + returned_chars) < total_chars
        if line_numbers:
            sliced = '\n'.join(f'{start_line_number + i}: {line}' for i, line in enumerate(raw_slice.split('\n')))
        else:
            sliced = raw_slice

        result = {**base_result, 'content': sliced}
        if is_truncated or offset > 0:
            result['truncated'] = is_truncated
            result['total_chars'] = total_chars
            result['returned_chars'] = returned_chars
            result['offset'] = offset
            if is_truncated:
                result['next_offset'] = offset + returned_chars
        return JSONCodec.dumps(result, ensure_ascii=False)

    serialized = render_chars(char_limit)
    if not output_max_chars or len(serialized) <= output_max_chars or char_limit == 0:
        return serialized

    return _fit_json_budget(0, char_limit - 1, output_max_chars, render_chars)


async def view_file(
    file_id: str,
    offset: int = 0,
    max_chars: int = VIEW_FILE_DEFAULT_MAX_CHARS,
    line_numbers: bool = False,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    __request__: Request = None,
    __user__: dict = None,
    __model_knowledge__: Optional[list[dict]] = None,
) -> str:
    """
    Get the content of a file by its ID, from this chat or a knowledge base. Supports pagination for large files.

    :param file_id: The ID of the file to retrieve
    :param offset: Character offset to start reading from (default: 0)
    :param max_chars: Maximum characters to return (a server-side hard cap applies)
    :param line_numbers: If true, prefix each line with its 1-indexed line number
    :param start_line: Optional 1-indexed start line (overrides offset/max_chars when set)
    :param end_line: Optional 1-indexed end line (inclusive; reads from line 1 if no start line is given)
    :return: JSON with the file's id, filename, content, and pagination metadata if truncated
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    # Coerce parameters from LLM tool calls (may come as strings)
    if isinstance(offset, str):
        try:
            offset = int(offset)
        except ValueError:
            offset = 0
    if isinstance(max_chars, str):
        try:
            max_chars = int(max_chars)
        except ValueError:
            max_chars = VIEW_FILE_DEFAULT_MAX_CHARS

    # Enforce hard cap
    max_chars = min(max(max_chars, 1), VIEW_FILE_MAX_CHARS)
    offset = max(offset, 0)

    try:
        from open_webui.models.files import Files

        file = await Files.get_file_by_id(file_id)
        if not file:
            return JSONCodec.dumps({'error': 'File not found'})

        if not await _has_read_access_to_file(file, __user__, __model_knowledge__):
            return JSONCodec.dumps({'error': 'File not found'})

        # Citations name the knowledge base a file was read from, when the user can read one holding it.
        from open_webui.models.access_grants import AccessGrants
        from open_webui.models.knowledge import Knowledges

        knowledge_info = None
        for knowledge_base in await Knowledges.get_knowledges_by_file_id(file.id):
            if (
                __user__.get('role') == 'admin'
                or knowledge_base.user_id == __user__.get('id')
                or await AccessGrants.has_access(
                    user_id=__user__.get('id'),
                    resource_type='knowledge',
                    resource_id=knowledge_base.id,
                    permission='read',
                )
            ):
                knowledge_info = {'id': knowledge_base.id, 'name': knowledge_base.name}
                break

        return await _view_file_content(
            file, offset, max_chars, line_numbers, start_line, end_line, knowledge_info=knowledge_info
        )
    except Exception as e:
        log.exception(f'view_file error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def display_file(
    path: str,
    page: int | None = None,
    inline: bool = False,
    __request__: Request = None,
    __user__: dict = None,
    __model_knowledge__: list[dict] | None = None,
) -> str:
    """
    Show a terminal, chat, or knowledge base file to the user.
    After display_file succeeds, do not display the same file again or emit Markdown for it.

    :param path: Terminal file path, or file_id or /api/v1/files/<file_id>/content for a chat or knowledge base file
    :param page: For PDF, DOCX, and PPTX files, open the preview at this 1-based page or slide number
    :param inline: Show terminal files inline instead of opening the file viewer; uploaded files always display inline
    :return: JSON with the file's path, name, content type, and display state
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available', 'exists': False})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available', 'exists': False})

    try:
        from open_webui.models.files import Files

        if '/' not in path:
            path = f'/api/v1/files/{path}/content'
        parts = path.split('/')
        if len(parts) != 6 or parts[:4] != ['', 'api', 'v1', 'files'] or parts[-1] != 'content':
            return JSONCodec.dumps(
                {'error': 'Use file_id or /api/v1/files/<file_id>/content for an uploaded file.', 'exists': False}
            )

        file = await Files.get_file_by_id(parts[4])
        if not file:
            return JSONCodec.dumps({'error': 'File not found', 'exists': False})

        if not await _has_read_access_to_file(file, __user__, __model_knowledge__):
            return JSONCodec.dumps({'error': 'File not found', 'exists': False})

        file_meta = file.meta or {}
        result = {
            'type': 'file',
            'source': 'open_webui',
            'exists': True,
            'displayed': True,
            'path': path,
            'full_path': path,
            'name': file_meta.get('name') or file.filename,
            'content_type': file_meta.get('content_type') or 'application/octet-stream',
            'mime_type': file_meta.get('content_type') or 'application/octet-stream',
        }
        if page:
            result['page'] = page
        return JSONCodec.dumps(result, ensure_ascii=False)
    except Exception as e:
        log.exception(f'display_file error: {e}')
        return JSONCodec.dumps({'error': str(e), 'exists': False})


async def list_knowledge(
    knowledge_id: Optional[str] = None,
    skip: int = 0,
    count: int = 50,
    __request__: Request = None,
    __user__: dict = None,
    __model_knowledge__: Optional[list[dict]] = None,
) -> str:
    """
    List knowledge bases, files, and notes attached to the current model.
    Use this first to discover what knowledge is available before querying or reading files.
    Without knowledge_id: returns KB summaries (name, description, file_count)
    plus standalone files and notes — no file listing inside KBs.
    With knowledge_id: includes paginated file listing for that specific KB.
    Use skip/count to page through large KBs.

    :param knowledge_id: Optional KB ID to get file listing for
    :param skip: Number of files to skip for pagination (default: 0)
    :param count: Maximum files per page (default: 50, max: 200)
    :return: JSON with knowledge_bases, files, and notes attached to this model
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    if not __model_knowledge__:
        return JSONCodec.dumps({'knowledge_bases': [], 'files': [], 'notes': []})

    # Coerce parameters from LLM tool calls (may come as strings)
    if isinstance(skip, str):
        try:
            skip = int(skip)
        except ValueError:
            skip = 0
    if isinstance(count, str):
        try:
            count = int(count)
        except ValueError:
            count = 50
    if isinstance(knowledge_id, str) and knowledge_id.lower() in ('none', 'null', ''):
        knowledge_id = None

    count = max(1, min(count, 200))

    try:
        from open_webui.models.access_grants import AccessGrants
        from open_webui.models.files import Files
        from open_webui.models.knowledge import Knowledges
        from open_webui.models.notes import Notes

        user_id = __user__.get('id')
        user_role = __user__.get('role', 'user')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]

        knowledge_bases = []
        files = []
        notes = []

        for item in __model_knowledge__:
            item_type = item.get('type')
            item_id = item.get('id')

            if item_type == 'collection':
                knowledge = await Knowledges.get_knowledge_by_id(item_id)
                if knowledge and (
                    user_role == 'admin'
                    or knowledge.user_id == user_id
                    or await AccessGrants.has_access(
                        user_id=user_id,
                        resource_type='knowledge',
                        resource_id=knowledge.id,
                        permission='read',
                        user_group_ids=set(user_group_ids),
                    )
                ):
                    file_count = await Knowledges.get_file_count_by_id(knowledge.id)

                    kb_entry = {
                        'id': knowledge.id,
                        'name': knowledge.name,
                        'description': knowledge.description or '',
                        'file_count': file_count,
                    }

                    # Include file listing only when this KB is targeted
                    if knowledge_id and knowledge_id == knowledge.id:
                        if file_count:
                            result = await Knowledges.search_files_by_id(
                                knowledge_id=knowledge.id,
                                user_id=user_id,
                                filter={},
                                skip=skip,
                                limit=count,
                            )
                            paged_files = result.items
                            kb_entry['files'] = [{'id': f.id, 'filename': f.filename} for f in paged_files]
                            kb_entry['files_skip'] = skip
                            kb_entry['files_count'] = len(paged_files)
                            kb_entry['files_total'] = file_count
                            kb_entry['has_more'] = skip + count < file_count

                    knowledge_bases.append(kb_entry)

            elif item_type == 'file':
                file = await Files.get_file_by_id(item_id)
                if file:
                    files.append(
                        {
                            'id': file.id,
                            'filename': file.filename,
                            'updated_at': file.updated_at,
                        }
                    )

            elif item_type == 'note':
                note = await Notes.get_note_by_id(item_id)
                if note and (user_role == 'admin' or await has_note_access(user_id, note, 'read')):
                    notes.append(
                        {
                            'id': note.id,
                            'title': note.title,
                        }
                    )

        return JSONCodec.dumps(
            {
                'knowledge_bases': knowledge_bases,
                'files': files,
                'notes': notes,
            },
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'list_knowledge error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def query_knowledge_files(
    query: str,
    knowledge_ids: Optional[list[str]] = None,
    count: int = 5,
    __request__: Request = None,
    __user__: dict = None,
    __model_knowledge__: list[dict] = None,
) -> str:
    """
    Search knowledge base files using semantic/vector search. Searches across collections (KBs),
    individual files, and notes that the user has access to.
    Helpful for internal documentation, uploaded knowledge, and attached model knowledge.

    :param query: The search query to find semantically relevant content
    :param knowledge_ids: Optional list of KB ids to limit search to specific knowledge bases
    :param count: Maximum number of results to return (default: 5)
    :return: JSON with relevant chunks containing content, source filename, and relevance score
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    # Coerce parameters from LLM tool calls (may come as strings)
    if isinstance(count, str):
        try:
            count = int(count)
        except ValueError:
            count = 5  # Default fallback

    # Handle knowledge_ids being string "None", "null", or empty
    if isinstance(knowledge_ids, str):
        if knowledge_ids.lower() in ('none', 'null', ''):
            knowledge_ids = None
        else:
            # Try to parse as JSON array if it looks like one
            try:
                knowledge_ids = JSONCodec.loads(knowledge_ids)
            except JSONCodec.JSONDecodeError:
                # Treat as single ID
                knowledge_ids = [knowledge_ids]

    try:
        from open_webui.models.access_grants import AccessGrants
        from open_webui.models.files import Files
        from open_webui.models.knowledge import Knowledges
        from open_webui.models.notes import Notes
        from open_webui.retrieval.external import retrieve_external_knowledge
        from open_webui.retrieval.utils import query_collection

        user_id = __user__.get('id')
        user_role = __user__.get('role', 'user')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]

        embedding_function = getattr(__request__.app.state, 'EMBEDDING_FUNCTION', None)
        if not embedding_function:
            return JSONCodec.dumps({'error': 'Embedding function not configured'})
        user_model = UserModel(**__user__)

        collection_names = []
        external_knowledges = []
        note_results = []  # Notes aren't vectorized, handle separately

        # If model has attached knowledge, use those
        if __model_knowledge__:
            for item in __model_knowledge__:
                item_type = item.get('type')
                item_id = item.get('id')

                if item_type == 'collection':
                    # Knowledge base - use KB ID as collection name
                    knowledge = await Knowledges.get_knowledge_by_id(item_id)
                    if knowledge and (
                        user_role == 'admin'
                        or knowledge.user_id == user_id
                        or await AccessGrants.has_access(
                            user_id=user_id,
                            resource_type='knowledge',
                            resource_id=knowledge.id,
                            permission='read',
                            user_group_ids=set(user_group_ids),
                        )
                    ):
                        if (knowledge.meta or {}).get('source') == 'external':
                            external_knowledges.append(knowledge)
                        else:
                            collection_names.append(item_id)

                elif item_type == 'file':
                    # Individual file - use file-{id} as collection name
                    file = await Files.get_file_by_id(item_id)
                    if file:
                        collection_names.append(f'file-{item_id}')

                elif item_type == 'note':
                    # Note - always return full content as context
                    note = await Notes.get_note_by_id(item_id)
                    if note and (user_role == 'admin' or await has_note_access(user_id, note, 'read')):
                        content = note.data.get('content', {}).get('md', '')
                        note_results.append(
                            {
                                'content': content,
                                'source': note.title,
                                'note_id': note.id,
                                'type': 'note',
                            }
                        )

        elif knowledge_ids:
            # User specified specific KBs
            for knowledge_id in knowledge_ids:
                knowledge = await Knowledges.get_knowledge_by_id(knowledge_id)
                if knowledge and (
                    user_role == 'admin'
                    or knowledge.user_id == user_id
                    or await AccessGrants.has_access(
                        user_id=user_id,
                        resource_type='knowledge',
                        resource_id=knowledge.id,
                        permission='read',
                        user_group_ids=set(user_group_ids),
                    )
                ):
                    if (knowledge.meta or {}).get('source') == 'external':
                        external_knowledges.append(knowledge)
                    else:
                        collection_names.append(knowledge_id)
        else:
            # No model knowledge and no specific IDs - search all accessible KBs
            result = await Knowledges.search_knowledge_bases(
                user_id,
                filter={
                    'query': '',
                    'user_id': user_id,
                    'group_ids': user_group_ids,
                },
                skip=0,
                limit=50,
            )
            for knowledge_base in result.items:
                if (knowledge_base.meta or {}).get('source') == 'external':
                    external_knowledges.append(knowledge_base)
                else:
                    collection_names.append(knowledge_base.id)

        chunks = []

        # Add note results first
        chunks.extend(note_results)

        # Query vector collections if any
        if collection_names:
            query_results = await query_collection(
                __request__,
                collection_names=collection_names,
                queries=[query],
                embedding_function=lambda queries, prefix: embedding_function(queries, prefix=prefix, user=user_model),
                k=count,
                user=user_model,
            )

            if query_results and 'documents' in query_results:
                documents = query_results.get('documents', [[]])[0]
                metadatas = query_results.get('metadatas', [[]])[0]
                distances = query_results.get('distances', [[]])[0]

                file_ids = {metadata['file_id'] for metadata in metadatas if metadata.get('file_id')}
                if file_ids:
                    file_names = {
                        file.id: (file.meta or {}).get('name')
                        for file in await Files.get_file_metadatas_by_ids(list(file_ids))
                    }
                    for metadata in metadatas:
                        file_name = file_names.get(metadata.get('file_id'))
                        if file_name:
                            if metadata.get('source') == metadata.get('name'):
                                metadata['source'] = file_name
                            metadata['name'] = file_name

                for idx, doc in enumerate(documents):
                    chunk_info = {
                        **filter_source_metadata(metadatas[idx]),
                        'content': doc,
                        'source': metadatas[idx].get('source', metadatas[idx].get('name', 'Unknown')),
                        'file_id': metadatas[idx].get('file_id', ''),
                    }
                    if idx < len(distances):
                        chunk_info['distance'] = distances[idx]
                    chunks.append(chunk_info)

        for knowledge in external_knowledges:
            query_results = await retrieve_external_knowledge(
                __request__,
                knowledge,
                queries=[query],
                count=count,
                user=user_model,
            )
            documents = query_results.get('documents', [[]])[0]
            metadatas = query_results.get('metadatas', [[]])[0]
            distances = query_results.get('distances', [[]])[0]

            for idx, doc in enumerate(documents):
                metadata = metadatas[idx] if idx < len(metadatas) else {}
                chunk_info = {
                    **filter_source_metadata(metadata),
                    'content': doc,
                    'source': metadata.get('source', metadata.get('name', knowledge.name)),
                    'type': 'external',
                    'knowledge_id': knowledge.id,
                }
                if idx < len(distances):
                    chunk_info['distance'] = distances[idx]
                chunks.append(chunk_info)

        # Limit to requested count
        chunks = chunks[:count]

        return JSONCodec.dumps(chunks, ensure_ascii=False)
    except Exception as e:
        log.exception(f'query_knowledge_files error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def query_knowledge_bases(
    query: str,
    count: int = 5,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search knowledge bases by semantic similarity to query.
    Finds KBs whose name/description match the meaning of your query.
    Helpful for discovering which knowledge base to query next.

    :param query: Natural language query describing what you're looking for
    :param count: Maximum results (default: 5)
    :return: JSON with matching KBs (id, name, description, similarity)
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        import heapq

        from open_webui.models.knowledge import Knowledges
        from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
        from open_webui.routers.knowledge import KNOWLEDGE_BASES_COLLECTION

        user_id = __user__.get('id')
        user_group_ids = [group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)]
        embedding_function = getattr(__request__.app.state, 'EMBEDDING_FUNCTION', None)
        if not embedding_function:
            return JSONCodec.dumps({'error': 'Embedding function not configured'})
        user_model = UserModel(**__user__)
        query_embedding = await embedding_function(
            query, prefix=await Config.get('rag.embedding_query_prefix'), user=user_model
        )

        # Min-heap of (distance, knowledge_base_id) - only holds top `count` results
        top_results_heap = []
        seen_ids = set()
        page_offset = 0
        page_size = 100

        while True:
            accessible_knowledge_bases = await Knowledges.search_knowledge_bases(
                user_id,
                filter={'user_id': user_id, 'group_ids': user_group_ids},
                skip=page_offset,
                limit=page_size,
            )

            if not accessible_knowledge_bases.items:
                break

            accessible_ids = [kb.id for kb in accessible_knowledge_bases.items]

            search_results = await ASYNC_VECTOR_DB_CLIENT.search(
                collection_name=KNOWLEDGE_BASES_COLLECTION,
                vectors=[query_embedding],
                filter={'knowledge_base_id': {'$in': accessible_ids}},
                limit=count,
            )

            if search_results and search_results.ids and search_results.ids[0]:
                result_ids = search_results.ids[0]
                result_distances = search_results.distances[0] if search_results.distances else [0] * len(result_ids)

                for knowledge_base_id, distance in zip(result_ids, result_distances):
                    if knowledge_base_id in seen_ids:
                        continue
                    seen_ids.add(knowledge_base_id)

                    if len(top_results_heap) < count:
                        heapq.heappush(top_results_heap, (distance, knowledge_base_id))
                    elif distance > top_results_heap[0][0]:
                        heapq.heapreplace(top_results_heap, (distance, knowledge_base_id))

            page_offset += page_size
            if len(accessible_knowledge_bases.items) < page_size:
                break
            if page_offset >= MAX_KNOWLEDGE_BASE_SEARCH_ITEMS:
                break

        # Sort by distance descending (best first) and fetch KB details
        sorted_results = sorted(top_results_heap, key=lambda x: x[0], reverse=True)

        matching_knowledge_bases = []
        for distance, knowledge_base_id in sorted_results:
            knowledge_base = await Knowledges.get_knowledge_by_id(knowledge_base_id)
            if knowledge_base:
                matching_knowledge_bases.append(
                    {
                        'id': knowledge_base.id,
                        'name': knowledge_base.name,
                        'description': knowledge_base.description or '',
                        'similarity': round(distance, 4),
                    }
                )

        return JSONCodec.dumps(matching_knowledge_bases, ensure_ascii=False)

    except Exception as e:
        log.exception(f'query_knowledge_bases error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Skills tools


async def view_skill(
    id: str,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __event_call__: callable = None,
) -> str:
    """Read skill instructions and file list. Large skills return an opening preview and next_offset.

    :param id: Skill ID from the available skills manifest.
    """
    if __request__ is None or not __user__:
        return JSONCodec.dumps({'error': 'Request and user context required'})
    try:
        if is_machine_ref(id):
            from open_webui.utils.machines import get_machine_skill

            skill_name = unquote(strip_machine_prefix(id))
            skill = await get_machine_skill(
                __request__,
                __user__,
                __metadata__ if __metadata__ is not None else {},
                skill_name,
                {'__event_call__': __event_call__},
                overview=True,
            )
            if not skill:
                return JSONCodec.dumps({'error': f"Skill '{id}' not found"})
            return JSONCodec.dumps(skill, ensure_ascii=False)

        from types import SimpleNamespace

        from open_webui.models.skills import get_skill_snapshot
        from open_webui.routers.skills import authorized_skill
        from open_webui.utils.skill_files import file_summaries

        actor = SimpleNamespace(**__user__)
        skill = await authorized_skill(id.lower(), actor)
        if not skill.is_active:
            await authorized_skill(skill.id, actor, 'write')
        metadata = __metadata__ if __metadata__ is not None else {}
        context = metadata.get('chat_context') or {}
        metadata['chat_context'] = context
        versions = context.setdefault('skill_versions', {})
        version_id = skill.version_id
        snapshot = await get_skill_snapshot(skill, version_id)
        versions[skill.id] = version_id
        return JSONCodec.dumps(
            {
                'id': skill.id,
                'name': snapshot['name'],
                **await skill_overview(snapshot['content'], file_summaries(snapshot['data']['files'])),
            },
            ensure_ascii=False,
        )
    except Exception as error:
        return JSONCodec.dumps({'error': getattr(error, 'detail', str(error))})


async def read_skill_file(
    id: str,
    path: str,
    offset: int = 0,
    max_chars: int = 10000,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __event_call__: callable = None,
) -> str:
    """Read a skill file from the loaded snapshot. Terminal skills support SKILL.md only.

    :param id: Skill ID.
    :param path: Relative path within the skill.
    :param offset: Character offset for paging text.
    :param max_chars: Maximum characters to return, capped by the admin skill content limit (default 10000).
    """
    try:
        from types import SimpleNamespace
        from urllib.parse import urlencode

        from open_webui.models.skills import get_skill_snapshot
        from open_webui.routers.skills import authorized_skill
        from open_webui.utils.skill_files import file_summaries

        if not __user__ or __request__ is None:
            raise ValueError('Request and user context required')
        if is_machine_ref(id):
            from open_webui.utils.machines import get_machine_skill

            if path != 'SKILL.md':
                raise ValueError('Machine skills support SKILL.md only; use terminal tools for supporting files.')
            skill = await get_machine_skill(
                __request__,
                __user__,
                __metadata__ if __metadata__ is not None else {},
                unquote(strip_machine_prefix(id)),
                {'__event_call__': __event_call__},
                offset=offset,
                max_chars=max_chars,
                refresh=False,
            )
            if not skill:
                raise ValueError(f"Skill '{id}' not found")
            return JSONCodec.dumps(
                {'path': path, 'content': skill['content'], 'next_offset': skill['next_offset']}, ensure_ascii=False
            )
        skill = await authorized_skill(id, SimpleNamespace(**__user__))
        if not skill.is_active:
            await authorized_skill(id, SimpleNamespace(**__user__), 'write')
        metadata = __metadata__ if __metadata__ is not None else {}
        context = metadata.get('chat_context') or {}
        metadata['chat_context'] = context
        versions = context.setdefault('skill_versions', {})
        version_id = versions.get(skill.id) or skill.version_id
        snapshot = await get_skill_snapshot(skill, version_id)
        versions[skill.id] = version_id
        file = next((f for f in snapshot['data']['files'] if f['path'] == path), None)
        if file is None:
            raise ValueError('File not found')
        if file.get('encoding'):
            return JSONCodec.dumps(
                {
                    **file_summaries([file])[0],
                    'url': '/workspace/skills/edit?' + urlencode({'id': id, 'path': path}),
                }
            )
        return JSONCodec.dumps(
            {
                'path': path,
                **await skill_content_page(file['content'], offset, max_chars),
            },
            ensure_ascii=False,
        )
    except Exception as error:
        return JSONCodec.dumps({'error': getattr(error, 'detail', str(error))})


async def grep_skill_files(
    id: str,
    pattern: str,
    path: str | None = None,
    case_insensitive: bool = True,
    max_results: int = 10,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
    __event_call__: callable = None,
) -> str:
    """Search skill files for text or regex matches.

    Literal text or auto-detected RE2 regex; no lookarounds/backreferences, and shorthand character classes are ASCII-only.
    Searches each line for non-empty, non-overlapping matches and returns merged, bounded excerpts (6000 characters total).
    Offsets and match_length describe the first match in each excerpt, in original-file characters; total_matches counts
    occurrences, not excerpts. Omitted excerpts have compact locations in omitted_matches; omitted_matches_truncated
    indicates when more locations remain. Terminal skills support SKILL.md only. No skill version is created.

    :param id: Skill ID, including machine: IDs.
    :param pattern: Text or auto-detected regex to find (up to 4096 characters).
    :param path: Optional exact skill file path; otherwise search all text files, skipping binary files.
    :param case_insensitive: Ignore case when matching (default true).
    :param max_results: Maximum excerpts to return, from 1 to 30 (default 10).
    """
    from open_webui.utils.skill_files import SKILL_GREP_MAX_CHARS, grep_skill_content

    try:
        if __request__ is None or not __user__:
            raise ValueError('Request and user context required')
        metadata = __metadata__ if __metadata__ is not None else {}
        if is_machine_ref(id):
            from open_webui.utils.machines import load_machine_skill

            if path is not None and path != 'SKILL.md':
                raise ValueError('Machine skills support SKILL.md only; use terminal tools for supporting files.')
            skill = await load_machine_skill(
                __request__,
                __user__,
                metadata,
                unquote(strip_machine_prefix(id)),
                {'__event_call__': __event_call__},
                refresh=False,
            )
            if skill is None:
                raise ValueError(f"Skill '{id}' not found")
            files = [{'path': 'SKILL.md', 'content': skill['content']}]
        else:
            from types import SimpleNamespace

            from open_webui.models.skills import get_skill_snapshot
            from open_webui.routers.skills import authorized_skill

            actor = SimpleNamespace(**__user__)
            skill = await authorized_skill(id, actor)
            if not skill.is_active:
                await authorized_skill(id, actor, 'write')
            context = metadata.get('chat_context') or {}
            metadata['chat_context'] = context
            versions = context.setdefault('skill_versions', {})
            version_id = versions.get(skill.id) or skill.version_id
            snapshot = await get_skill_snapshot(skill, version_id)
            versions[skill.id] = version_id
            files = snapshot['data']['files']
            if path is not None:
                file = next((file for file in files if file['path'] == path), None)
                if file is None:
                    raise ValueError('File not found')
                if file.get('encoding'):
                    raise ValueError('File is not a text file')
                files = [file]
        return await asyncio.to_thread(grep_skill_content, files, pattern, case_insensitive, max_results)
    except Exception as error:
        detail = str(getattr(error, 'detail', str(error)))
        result = JSONCodec.dumps({'error': detail}, ensure_ascii=False)
        while len(result) > SKILL_GREP_MAX_CHARS:
            detail = detail[: max(0, len(detail) - (len(result) - SKILL_GREP_MAX_CHARS))]
            result = JSONCodec.dumps({'error': detail}, ensure_ascii=False)
        return result


async def create_skill(
    id: str,
    name: str,
    content: str,
    files: list[SkillFile] = None,
    commit_message: str = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """Create a private workspace skill with SKILL.md and optional UTF-8 supporting files. No terminal is needed.

    :param id: Unique lowercase skill slug.
    :param name: Display name.
    :param content: Complete SKILL.md text, including name and description frontmatter.
    :param files: Optional supporting files, each with path and content. UTF-8 text only.
    :param commit_message: Optional description of this save.
    """
    try:
        from types import SimpleNamespace

        from open_webui.models.skills import SkillForm
        from open_webui.routers.skills import create_new_skill
        from open_webui.utils.access_control import has_permission
        from open_webui.utils.skill_files import frontmatter

        if __request__ is None or not __user__:
            raise ValueError('Request and user context required')
        files = [f.model_dump(exclude_none=True) if isinstance(f, SkillFile) else f for f in files or []]
        if any(f.get('encoding') or f.get('path') == 'SKILL.md' for f in files):
            raise ValueError('Supporting files must be UTF-8 text; pass SKILL.md in content')
        # Agent authoring requires the workspace editor permission, not just import access.
        if __user__.get('role') != 'admin' and not await has_permission(
            __user__['id'], 'workspace.skills', await Config.get('user.permissions')
        ):
            raise ValueError('Skill authoring permission required')
        result = await create_new_skill(
            __request__,
            SkillForm(
                id=id,
                name=name,
                content=content,
                description=str(frontmatter(content).get('description', '')),
                files=[{'path': 'SKILL.md', 'content': content}, *(files or [])],
                commit_message=commit_message,
                access_grants=[],
            ),
            SimpleNamespace(**__user__),
            None,
        )
        return JSONCodec.dumps({'id': result.id, 'url': '/workspace/skills/edit?id=' + result.id})
    except Exception as error:
        return JSONCodec.dumps({'error': getattr(error, 'detail', str(error))})


async def update_skill_files(
    id: str,
    operations: list[SkillFileOperation],
    commit_message: str = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
) -> str:
    """Save file operations as a new skill version, preserving untouched files. If the skill changed since it was read, call view_skill again and reapply the edit.

    :param id: Skill to edit. Requires write access.
    :param operations: File operations: {op: put, path, content}, {op: move, path, destination}, or {op: delete, path}. Use put with path SKILL.md to edit the instructions. Text writes only.
    :param commit_message: Optional description of the change.
    """
    try:
        from types import SimpleNamespace

        from open_webui.events import EVENTS, publish_event
        from open_webui.models.skills import Skills
        from open_webui.routers.skills import authorized_skill

        if __request__ is None or not __user__:
            raise ValueError('Request and user context required')
        user = SimpleNamespace(**__user__)
        skill = await authorized_skill(id, user, 'write')
        metadata = __metadata__ if __metadata__ is not None else {}
        context = metadata.get('chat_context') or {}
        metadata['chat_context'] = context
        versions = context.setdefault('skill_versions', {})
        expected_version_id = versions.get(skill.id) or skill.version_id
        operations = [
            op.model_dump(exclude_none=True) if isinstance(op, SkillFileOperation) else op for op in operations or []
        ]
        if any(op.get('encoding') for op in operations):
            raise ValueError('Agent file writes support UTF-8 text only')
        result = await Skills.update_skill_by_id(
            id,
            {
                'expected_version_id': expected_version_id,
                'operations': operations or [],
                'commit_message': commit_message,
            },
            user_id=user.id,
        )
        versions[skill.id] = result.version_id
        await publish_event(__request__, EVENTS.SKILL_UPDATED, actor=user, subject_id=id, data={'name': result.name})
        return JSONCodec.dumps({'id': result.id})
    except Exception as error:
        detail = getattr(error, 'detail', str(error))
        if isinstance(detail, dict) and detail.get('code') == 'version_conflict':
            detail = {
                'code': 'version_conflict',
                'message': 'Skill changed. Call view_skill again and reapply the edit.',
            }
        return JSONCodec.dumps({'error': detail})


# Tool search


async def search_tools(
    query: str,
    count: int = 5,
    __metadata__: dict = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Discover available tools by capability and return their full definitions.
    Pass the exact tool name when you already know it.
    Invoke results with call_tool(calls=[{"tool_name": "exact_name", "params": "{}"}, ...]).
    Each params value is a JSON-encoded object matching that tool's parameters.
    Batch independent calls together. Do not call deferred tools directly by name.

    :param query: Keywords describing the capability you need (e.g. "jira create issue"), or an exact tool name
    :param count: Maximum number of results to return (default: 5, max: 20)
    :return: JSON with the definitions of the matching tools, which can then be invoked through call_tool
    """
    from open_webui.utils.tool_search import ToolSearchError, rank_deferred_tools

    tools = __metadata__['tools']
    candidates = {name: tools[name]['spec'] for name in __metadata__['deferred_tools']}
    try:
        matches = await rank_deferred_tools(
            query,
            candidates,
            count,
            request=__request__,
            user=UserModel(**__user__) if __user__ else None,
        )
    except ToolSearchError as error:
        return JSONCodec.dumps({'error': str(error)})
    if not matches:
        return JSONCodec.dumps(
            {'tools': [], 'message': 'No matching tools found. Try different keywords or the exact tool name.'}
        )
    return JSONCodec.dumps({'tools': [candidates[name] for name in matches]}, ensure_ascii=False)


# To-do tools

from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

VALID_TODO_STATUSES = {'pending', 'in_progress', 'completed', 'cancelled'}


class TodoItem(BaseModel):
    id: Optional[str] = Field(None, description='Unique identifier for the to-do. Auto-generated if omitted.')
    content: str = Field(..., description='To-do description.')
    status: Literal['pending', 'in_progress', 'completed', 'cancelled'] = Field('pending', description='To-do status.')


def _todo_summary(all_todos: list[dict]) -> dict:
    """Build summary counts for a to-do list."""
    pending = sum(1 for t in all_todos if t['status'] == 'pending')
    in_progress = sum(1 for t in all_todos if t['status'] == 'in_progress')
    completed = sum(1 for t in all_todos if t['status'] == 'completed')
    cancelled = sum(1 for t in all_todos if t['status'] == 'cancelled')
    return {
        'total': len(all_todos),
        'pending': pending,
        'in_progress': in_progress,
        'completed': completed,
        'cancelled': cancelled,
    }


async def _emit_todos(event_emitter, all_todos: list[dict]):
    """Persist to-do state to the UI."""
    if event_emitter:
        await event_emitter(
            {
                'type': 'chat:message:todos',
                'data': {
                    'todos': all_todos,
                },
            }
        )


async def write_todos(
    todos: list[TodoItem],
    __chat_id__: str = None,
    __message_id__: str = None,
    __event_emitter__: callable = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Write the visible to-do checklist for multi-step work so progress can be shown in chat.
    Send the whole list every time: it replaces the old one. Change an item's status by sending the list again.

    :param todos: List of to-do items. Each item: content (string, required), status (pending|in_progress|completed|cancelled, default pending), id (optional, auto-generated).
    :return: JSON with the full to-do list and summary counts
    """
    if not is_saved_chat_id(__chat_id__):
        return JSONCodec.dumps({'error': 'Saved chat context not available'})

    try:
        all_todos = []
        for idx, todo in enumerate(todos):
            if hasattr(todo, 'model_dump'):
                d = todo.model_dump(exclude_none=True)
            elif isinstance(todo, dict):
                d = todo
            else:
                d = dict(todo)

            content = str(d.get('content', '')).strip()
            if not content:
                continue

            item_id = str(d.get('id', '') or '').strip() or str(idx + 1)
            status = str(d.get('status', 'pending')).strip().lower()
            if status not in VALID_TODO_STATUSES:
                status = 'pending'

            all_todos.append({'id': item_id, 'content': content, 'status': status})

        await Chats.update_chat_todos_by_id(__chat_id__, all_todos)
        await _emit_todos(__event_emitter__, all_todos)

        return JSONCodec.dumps(
            {'todos': all_todos, 'summary': _todo_summary(all_todos)},
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'write_todos error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Model tools


class ModelFields(BaseModel, extra='forbid'):
    name: str | None = Field(None, description='Display name.')
    system: str | None = Field(
        None, description='Complete system prompt: role, task, audience, tone, output format and limits.'
    )
    description: str | None = Field(None, description='One sentence on what the model is for.')
    suggestions: list[str] | None = Field(None, description='A few short starter prompts a user could send first.')
    base_model_id: str | None = Field(None, description="Model to build on. Omit on create to use this chat's model.")
    tool_ids: list[str] | None = Field(None, description='Workspace tool IDs to attach.')
    skill_ids: list[str] | None = Field(None, description='Workspace skill IDs to attach.')
    knowledge: list[dict] | None = Field(
        None, description='Items to attach, each {id, name, type}, type collection (knowledge base) or file.'
    )


async def manage_model(
    method: Literal['view', 'create', 'update'],
    id: str = None,
    model: ModelFields = None,
    commit_message: str = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
) -> str:
    """View, create or update a workspace model: a base model plus system prompt, suggestions, tools, skills, knowledge.
    view: read the model, including its raw system prompt. Do this before update and edit from its text.
    create: a private model from id and model (name and system at least). To save this chat, base the prompt on it.
    update: save the fields given as a new version; lists replace old ones. If it changed since view, view it again.

    :param method: view, create or update.
    :param id: Model ID; for create a unique lowercase slug, e.g. leftover-recipe-maker. Omit to use this chat's model.
    :param model: Fields to set on create or update. Only the fields given change.
    :param commit_message: Optional description of an update.
    """
    try:
        from types import SimpleNamespace

        from open_webui.models.models import ModelForm, ModelMeta, ModelParams
        from open_webui.routers.models import create_new_model, get_model_by_id, update_model_by_id

        if __request__ is None or not __user__:
            raise ValueError('Request and user context required')
        user = SimpleNamespace(**__user__)
        metadata = __metadata__ if __metadata__ is not None else {}
        versions = metadata.setdefault('chat_context', {}).setdefault('model_versions', {})
        model = ModelFields.model_validate(model or {})
        meta = {
            'description': model.description,
            'suggestion_prompts': (
                [{'content': s} for s in model.suggestions] if model.suggestions is not None else None
            ),
            'toolIds': model.tool_ids,
            'skillIds': model.skill_ids,
            'knowledge': model.knowledge,
        }
        meta = {key: value for key, value in meta.items() if value is not None}

        if method == 'create':
            base_model_id = model.base_model_id
            if not base_model_id:
                # Build on the model under this chat's model, or on it when it is a base model.
                current = __request__.app.state.MODELS.get(metadata.get('model_id')) or {}
                base_model_id = (current.get('info') or {}).get('base_model_id') or current.get('id')
            result = await create_new_model(
                __request__,
                ModelForm(
                    id=id,
                    base_model_id=base_model_id,
                    name=model.name,
                    meta=ModelMeta(**meta),
                    params=ModelParams(system=model.system),
                    access_grants=[],
                ),
                user,
                None,
            )
            return JSONCodec.dumps(
                {
                    'id': result['id'],
                    'url': '/workspace/models/edit?id=' + quote(result['id']),
                    'chat_url': '/?models=' + quote(result['id']),
                }
            )

        saved = await get_model_by_id(id or metadata.get('model_id'), user, None)
        if not saved.write_access:
            raise ValueError('Write access to this model required')

        if method == 'view':
            versions[saved.id] = saved.version_id
            current = saved.meta.model_dump()
            return JSONCodec.dumps(
                {
                    'id': saved.id,
                    'model': {
                        'name': saved.name,
                        'system': saved.params.model_dump().get('system'),
                        'description': current.get('description'),
                        'suggestions': [s.get('content') for s in current.get('suggestion_prompts') or []],
                        'base_model_id': saved.base_model_id,
                        'tool_ids': current.get('toolIds') or [],
                        'skill_ids': current.get('skillIds') or [],
                        'knowledge': current.get('knowledge') or [],
                    },
                },
                ensure_ascii=False,
            )

        if versions.get(saved.id, saved.version_id) != saved.version_id:
            raise ValueError('Model changed. View it again and reapply the edit.')
        params = saved.params.model_dump()
        if model.system is not None:
            params['system'] = model.system
        # The router checks write access and newly attached files.
        result = await update_model_by_id(
            __request__,
            ModelForm(
                id=saved.id,
                base_model_id=model.base_model_id or saved.base_model_id,
                name=model.name or saved.name,
                meta=ModelMeta(**{**saved.meta.model_dump(exclude_none=True), **meta}),
                params=ModelParams(**params),
                commit_message=commit_message,
            ),
            user,
            None,
        )
        versions[saved.id] = result['version_id']
        return JSONCodec.dumps({'id': saved.id, 'url': '/workspace/models/edit?id=' + quote(saved.id)})
    except Exception as error:
        return JSONCodec.dumps({'error': getattr(error, 'detail', str(error))})


class ToolFields(BaseModel, extra='forbid'):
    name: str | None = Field(None, description='Display name.')
    description: str | None = Field(None, description='Short description of what the tool does.')
    content: str | None = Field(None, description='Complete Python source, without Markdown fences.')


async def manage_tool(
    method: Literal['view', 'create', 'update'],
    id: str,
    tool: ToolFields = None,
    commit_message: str = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
) -> str:
    """View, create or update a private Python tool in the workspace.
    Source must define a Tools class with public methods, type hints, and descriptive docstrings.
    Use Valves or UserValves for credentials; do not embed secrets. Saving executes the Python module on the server.
    view: read the tool, including its source. Do this before update and edit from its text.
    create: a private tool from id and tool (name, description and content).
    update: save the fields given as a new version. If it changed since view, view it again.

    :param method: view, create or update.
    :param id: Toolkit ID; for create a unique lowercase Python identifier.
    :param tool: Fields to set on create or update. Only the fields given change.
    :param commit_message: Optional description of an update.
    """
    try:
        from types import SimpleNamespace

        from open_webui.models.tools import ToolForm, ToolMeta
        from open_webui.routers.tools import create_new_tools, get_tools_by_id, update_tools_by_id

        if __request__ is None or not __user__:
            raise ValueError('Request and user context required')
        if id.startswith('server:'):
            raise ValueError("Tool servers are connections, not workspace tools; they can't be viewed or edited here.")
        user = SimpleNamespace(**__user__)
        metadata = __metadata__ if __metadata__ is not None else {}
        versions = metadata.setdefault('chat_context', {}).setdefault('tool_versions', {})
        tool = ToolFields.model_validate(tool or {})

        if method == 'create':
            result = await create_new_tools(
                __request__,
                ToolForm(
                    id=id,
                    name=tool.name,
                    content=tool.content,
                    meta={'description': tool.description},
                    access_grants=[],
                ),
                user,
                None,
            )
            return JSONCodec.dumps({'id': result.id, 'url': '/workspace/tools/edit?id=' + quote(result.id)})

        saved = await get_tools_by_id(id, user, None)
        if not saved.write_access:
            raise ValueError('Write access to this tool required')

        if method == 'view':
            versions[saved.id] = saved.version_id
            return JSONCodec.dumps(
                {
                    'id': saved.id,
                    'tool': {'name': saved.name, 'description': saved.meta.description, 'content': saved.content},
                },
                ensure_ascii=False,
            )

        if versions.get(saved.id, saved.version_id) != saved.version_id:
            raise ValueError('Tool changed. View it again and reapply the edit.')
        meta = saved.meta.model_dump(exclude_none=True)
        if tool.description is not None:
            meta['description'] = tool.description
        # The router checks write access and the permission to change code.
        result = await update_tools_by_id(
            __request__,
            saved.id,
            ToolForm(
                id=saved.id,
                name=tool.name or saved.name,
                content=tool.content or saved.content,
                meta=ToolMeta(**meta),
                commit_message=commit_message,
            ),
            user,
            None,
        )
        versions[saved.id] = result.version_id
        return JSONCodec.dumps({'id': saved.id, 'url': '/workspace/tools/edit?id=' + quote(saved.id)})
    except Exception as error:
        return JSONCodec.dumps({'error': getattr(error, 'detail', str(error))})


# Automation tools


class AutomationPromptForm(BaseModel):
    type: Literal['prompt'] = 'prompt'
    prompt: str = Field(..., description='What the current model is asked on every run.')
    new_chat: bool = Field(True, description='True starts a new chat each run; false continues this chat.')


class AutomationCodeForm(BaseModel):
    type: Literal['code'] = 'code'
    code: str = Field(
        ...,
        description=(
            'Python run without a model on every trigger, in a sandbox: no generators (yield), and only some of the standard '
            'library (json, re, datetime and hashlib work). Call tools from this chat as '
            '`await call_tool("namespace.name", {arguments})` with a literal path: the namespace is the MCP server id, '
            'the tool id, "machine" for the machine\'s tools, or "builtin" for built-ins such as notify, search_web and fetch_url, e.g. "gmail.search_emails". Receives `state` (the state the '
            'last run returned, first None), `args`, `now`, `trigger` ({"type": "schedule" | "webhook" | "manual"}) and '
            '`event` (a webhook\'s body). Return nothing to stay quiet, or {"state", "done", "next_run_at", "prompt"}: '
            '`prompt` runs with the current model, `done` turns the automation off, `next_run_at` ("20m", '
            '"in 2 hours" or an RFC 3339 time) replaces the next scheduled run once.'
        ),
    )
    args: Optional[Any] = Field(None, description='JSON passed to every run as `args`.')
    new_chat: bool = Field(False, description='True sends each prompt to a new chat; false sends them to this chat.')


# Untagged, so an action without a type is read by its fields, as the schema's type defaults promise.
AutomationActionForm = Union[AutomationPromptForm, AutomationCodeForm]


async def _automation_action(action, metadata: dict, user_id: str, saved_tools: list[dict]) -> dict:
    """The stored action for a form from this chat: its model and machine, and where sent prompts go."""
    from open_webui.utils.automations import get_automation_tools

    action = TypeAdapter(AutomationActionForm).validate_python(
        action.model_dump() if isinstance(action, BaseModel) else action
    )
    model_id = metadata.get('model_id') or (
        metadata.get('model', {}).get('id') if isinstance(metadata.get('model'), dict) else None
    )
    if not model_id:
        raise ValueError('Could not detect current model')
    current_chat_id = metadata.get('chat_id') or ''
    target = None
    if current_chat_id.startswith('channel:'):
        target = {
            'type': 'channel',
            'channel_id': current_chat_id.removeprefix('channel:'),
            'new_thread': action.new_chat,
        }
    elif not action.new_chat:
        # Continue the chat it was asked from, when that chat is the user's own saved chat.
        chat = (
            await Chats.get_chat_by_id_and_user_id(current_chat_id, user_id)
            if current_chat_id and not current_chat_id.startswith('local:')
            else None
        )
        target = {'new_chat': False, 'chat_id': chat.id if chat else None}
    data = {**action.model_dump(exclude={'new_chat'}), 'model_id': model_id, 'target': target}
    data['machine'] = {'server_id': metadata['machine_id']} if metadata.get('machine_id') else None
    if action.type == 'code':
        data['tools'] = await get_automation_tools(action.code, metadata.get('tools'), saved_tools)
    return data


class AutomationFields(BaseModel, extra='forbid'):
    name: str | None = Field(None, description='A short descriptive name.')
    action: AutomationActionForm | None = Field(
        None,
        description=(
            'What it does: a prompt or code. On update the model, machine and destination stay unless new_chat '
            "is given; code is re-checked against this chat's tools."
        ),
    )
    triggers: list[AutomationSchedule] | None = Field(
        None,
        description=(
            'When it runs. Omit on create for manual runs only. On update a webhook set in the editor is kept; '
            '[] removes the schedules.'
        ),
    )
    folder: bool | None = Field(
        None,
        description=(
            "Whether it and its runs go in this chat's folder, where everyone who can open the folder can read them. "
            'True unless set on create; on update, omit to leave it where it is. Use false when runs would show '
            "personal information, such as the user's email."
        ),
    )
    expires_at: str | None = Field(
        None,
        description=(
            'When it stops for good, whatever its triggers: "8h", "in 2 hours", or an RFC 3339 time with a timezone. '
            'On update, an empty string removes it.'
        ),
    )
    next_run_at: str | None = Field(
        None,
        description='Update only: when it runs next, once, instead of at its next scheduled time, in the same forms.',
    )
    is_active: bool | None = Field(None, description='Update only: false pauses it, true resumes it.')


async def manage_automation(
    method: Literal['view', 'create', 'update', 'delete'],
    id: str = None,
    automation: AutomationFields = None,
    __request__: Request = None,
    __user__: dict = None,
    __metadata__: dict = None,
) -> str:
    """
    View, create, update or delete an automation: what it does (action) and when it runs (triggers).
    view reads it, including its full prompt or code. Do this before update and edit from its text.
    Use create when the user asks to schedule, remind, repeat, watch or check back on something, instead of waiting or polling.
    update changes only the fields given; is_active pauses or resumes it. In a run of an automation, omit id to view or update that automation, and use next_run_at to decide when it runs next.
    delete removes it and all its run history.

    A prompt action asks the current model on every run. A code action checks something without a model and sends a prompt
    only when there is something to act on; it runs once now as a preview, which sets the first state.
    Example code: found = await call_tool("gmail.search_emails", {"query": "from:landlord"})\nseen = (state or {}).get("seen", [])\nnew = [m for m in found if m["id"] not in seen]\nresult = {"state": {"seen": [m["id"] for m in found]}}\nif new:\n    result["prompt"] = "New email from the landlord: " + new[0]["subject"]\nreturn result

    Triggers are schedules with iCalendar RRULE strings, with DTSTART in the user's local time. Examples:
    - Every day at 9am: "DTSTART:20250101T090000\nRRULE:FREQ=DAILY"
    - Every Monday at 8am: "DTSTART:20250106T080000\nRRULE:FREQ=WEEKLY;BYDAY=MO"
    - Every 30 minutes: "RRULE:FREQ=MINUTELY;INTERVAL=30"
    - Once at a specific time: "DTSTART:20250415T140000\nRRULE:FREQ=DAILY;COUNT=1"

    :param method: view, create, update or delete
    :param id: The automation's ID, for view, update and delete
    :param automation: Fields to set on create or update; create needs name and action
    :return: JSON with the automation, its next runs, and for new code its preview result
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.automations import AutomationData, AutomationForm, AutomationRuns, Automations
        from open_webui.models.users import Users
        from open_webui.routers.automations import check_automation_expiry, check_automation_limits
        from open_webui.utils.access_control.automations import has_automation_access
        from open_webui.utils.auth import is_verified_user
        from open_webui.utils.timers import parse_timer_at
        from open_webui.utils.automations import (
            execute_automation_code,
            schedule_next_run,
            schedule_next_run_at,
            schedule_next_runs,
            localize_rrule,
            validate_rrule,
        )
        from open_webui.utils.recurrence import evaluate_recurrence

        user_id = __user__.get('id')
        user = await Users.get_user_by_id(user_id)
        if not is_verified_user(user):
            return JSONCodec.dumps({'error': 'User not found'})
        metadata = __metadata__ or {}
        automation = AutomationFields.model_validate(automation or {})

        saved = None
        if method != 'create':
            if method in ('view', 'update'):
                id = id or metadata.get('automation_id')
            if not id:
                return JSONCodec.dumps({'error': 'id is required outside a run of an automation'})
            saved = await Automations.get_by_id(id)
            if not saved:
                return JSONCodec.dumps({'error': 'Automation not found'})
            if method == 'view':
                if not await has_automation_access(user, saved, 'read'):
                    return JSONCodec.dumps({'error': 'Automation not found'})
                return JSONCodec.dumps(
                    {
                        'id': saved.id,
                        'name': saved.name,
                        'folder_id': saved.folder_id,
                        'triggers': [trigger for trigger in saved.data['triggers'] if trigger['type'] == 'schedule'],
                        'action': {key: value for key, value in saved.data['action'].items() if key != 'tools'},
                        'is_active': saved.is_active,
                        'next_run_at': saved.next_run_at,
                        'expires_at': saved.expires_at,
                    },
                    ensure_ascii=False,
                )
            # Anyone it's shared with for editing may pause or resume it; everything else is the owner's.
            if saved.user_id != user_id and (
                method == 'delete'
                or automation.model_fields_set - {'is_active'}
                or not await has_automation_access(user, saved, 'write')
            ):
                return JSONCodec.dumps({'error': 'Access denied'})

        if method == 'delete':
            await AutomationRuns.delete_by_automation(id)
            await Automations.delete(id)
            await refresh_access()
            return JSONCodec.dumps(
                {'status': 'success', 'message': f'Automation "{saved.name}" deleted'}, ensure_ascii=False
            )

        if method == 'create':
            if not automation.name or automation.action is None:
                return JSONCodec.dumps({'error': 'create needs name and action'})
            await check_automation_limits(__request__, user, None, None, is_create=True)

        folder_id = saved.folder_id if saved else None
        if automation.folder is False:
            folder_id = None
        elif automation.folder or not saved:
            folder_id = await _chat_folder_id(metadata, user_id) or folder_id

        triggers = saved.data['triggers'] if saved else []
        if automation.triggers is not None:
            new_triggers = [t.model_dump() for t in automation.triggers]
            for trigger in new_triggers:
                try:
                    trigger['rrule'] = await evaluate_recurrence(localize_rrule, trigger['rrule'], user.timezone)
                    await validate_rrule(trigger['rrule'], tz=user.timezone)
                except ValueError as e:
                    return JSONCodec.dumps({'error': f'Invalid schedule: {e}'})
                await check_automation_limits(__request__, user, trigger['rrule'], None)
            triggers = new_triggers + [t for t in triggers if t['type'] == 'webhook']

        chat_id = None
        if method == 'create':
            action = await _automation_action(automation.action, metadata, user_id, [])
        else:
            action = saved.data['action']
            if automation.action is not None:
                given = automation.action
                built = await _automation_action(given, metadata, user_id, action.get('tools', []))
                # Only what was given changes: the prompt or code, and where prompts go only when new_chat is set.
                action = {
                    **{key: built[key] for key in ('type', 'prompt', 'code', 'args', 'tools') if key in built},
                    'model_id': saved.data['action']['model_id'],
                    'machine': saved.data['action'].get('machine') or built.get('machine'),
                    'target': (
                        built['target'] if 'new_chat' in given.model_fields_set else saved.data['action'].get('target')
                    ),
                }
                if given.type == 'code' and 'args' not in given.model_fields_set:
                    action['args'] = saved.data['action'].get('args')
                if 'new_chat' in given.model_fields_set:
                    chat_id = (built['target'] or {}).get('chat_id')

        try:
            if saved and automation.expires_at is None:
                expires = saved.expires_at
            else:
                expires = parse_timer_at(automation.expires_at) if automation.expires_at else None
        except ValueError as e:
            return JSONCodec.dumps({'error': f'Invalid expires_at: {e}'})
        form = AutomationForm(
            name=automation.name if automation.name is not None else saved.name,
            folder_id=folder_id,
            data=AutomationData(triggers=triggers, action=action),
            is_active=saved.is_active if saved else True,
            expires_at=expires,
        )
        tz = user.timezone
        next_run = await schedule_next_run(form.data.model_dump(), tz=tz)
        if not saved or expires != saved.expires_at:
            check_automation_expiry(expires, next_run)

        if method == 'create':
            created = await Automations.insert(user_id, form, next_run)
            preview = None
            if action['type'] == 'code':
                try:
                    preview = await execute_automation_code(__request__, user, created, 'manual')
                except Exception as e:
                    await Automations.delete(created.id)
                    return JSONCodec.dumps({'error': f'The code failed its first run, so nothing was saved: {e}'})
                await Automations.update_state_by_id(created.id, preview.state if preview else None)

            return JSONCodec.dumps(
                {
                    'status': 'success',
                    'id': created.id,
                    'name': created.name,
                    'folder_id': created.folder_id,
                    'triggers': created.data['triggers'],
                    'action': {k: v for k, v in created.data['action'].items() if k != 'tools'},
                    'is_active': created.is_active,
                    'next_runs': [
                        run
                        for run in await schedule_next_runs(created.data, tz=tz)
                        if not created.expires_at or run < created.expires_at
                    ],
                    **({'preview': preview.model_dump() if preview else None} if action['type'] == 'code' else {}),
                },
                ensure_ascii=False,
            )

        updated = saved
        if automation.model_fields_set - {'is_active'}:
            updated = await Automations.update_by_id(id, form, next_run)
            if saved.folder_id != updated.folder_id:
                await refresh_access()
            if chat_id:
                # A save keeps the chat the runner last used; point it at the one this was asked from.
                await Automations.set_target_ref(id, 'chat_id', chat_id)
                updated = await Automations.get_by_id(id)
            if automation.next_run_at:
                try:
                    await Automations.update_state_by_id(
                        id, updated.state, await schedule_next_run_at(automation.next_run_at, user)
                    )
                except ValueError as e:
                    return JSONCodec.dumps({'error': f'Invalid next_run_at: {e}'})
                updated = await Automations.get_by_id(id)
        if automation.is_active is not None and automation.is_active != updated.is_active:
            # Pausing keeps the owner's schedule timezone.
            owner = user if updated.user_id == user_id else await Users.get_user_by_id(updated.user_id)
            updated = await Automations.toggle(
                id, await schedule_next_run(updated.data, tz=owner.timezone if owner else None)
            )

        return JSONCodec.dumps(
            {
                'status': 'success',
                'id': updated.id,
                'name': updated.name,
                'folder_id': updated.folder_id,
                'triggers': [t for t in updated.data['triggers'] if t['type'] == 'schedule'],
                'action': {k: v for k, v in updated.data['action'].items() if k != 'tools'},
                'is_active': updated.is_active,
                'next_run_at': updated.next_run_at,
                'expires_at': updated.expires_at,
                'next_runs': [
                    run
                    for run in await schedule_next_runs(updated.data, tz=tz)
                    if not updated.expires_at or run < updated.expires_at
                ],
            },
            ensure_ascii=False,
        )
    except HTTPException as e:
        return JSONCodec.dumps({'error': e.detail})
    except ValueError as e:
        return JSONCodec.dumps({'error': str(e)})
    except Exception as e:
        log.exception(f'manage_automation error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def list_automations(
    status: Optional[str] = None,
    folder_id: Optional[str] = None,
    count: int = 10,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    List the user's scheduled automations.

    :param status: Filter by status: "active", "paused", or omit for all
    :param folder_id: Only automations in this folder, by its ID; omit for all
    :param count: Maximum number of automations to return (default: 10)
    :return: JSON list of automations with id, name, action type and snippet, schedules, status, and next runs
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.automations import Automations, has_webhook
        from open_webui.models.users import Users
        from open_webui.utils.automations import schedule_next_runs

        user_id = __user__.get('id')
        user = await Users.get_user_by_id(user_id)

        result = await Automations.search_automations(
            user_id=user_id,
            status=status,
            folder_id=folder_id,
            skip=0,
            limit=count,
        )

        automations = []
        for item in result.items:
            action = item.data['action']
            text = action.get('prompt') or action.get('code') or ''
            snippet = text[:100] + ('...' if len(text) > 100 else '')

            automations.append(
                {
                    'id': item.id,
                    'name': item.name,
                    'folder_id': item.folder_id,
                    'action_type': action['type'],
                    'snippet': snippet,
                    'model_id': action['model_id'],
                    'target': action.get('target'),
                    'schedules': [t['rrule'] for t in item.data['triggers'] if t['type'] == 'schedule'],
                    'webhook': has_webhook(item.data),
                    'is_active': item.is_active,
                    'last_run_at': item.last_run_at,
                    'next_runs': [
                        run
                        for run in await schedule_next_runs(item.data, tz=user.timezone if user else None)
                        if not item.expires_at or run < item.expires_at
                    ],
                }
            )

        return JSONCodec.dumps(
            {'automations': automations, 'total': result.total},
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'list_automations error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Task tools


async def _task_context(user_id: str, chat_id: str | None, folder: str | None):
    """The user, the folders they can read, and the chat's folder and task, for the task tools."""
    from open_webui.utils.access_control.folders import accessible_folder_ids

    user = await Users.get_user_by_id(user_id)
    group_ids = {group.id for group in await Groups.get_groups_by_member_id(user_id, include_inherited=True)}
    readable = accessible_folder_ids(user_id, group_ids, 'read')
    chat = await Chats.get_chat_by_id(chat_id) if is_saved_chat_id(chat_id) else None
    folder_id = None
    if folder and folder.strip():
        from open_webui.internal.db import get_async_db_context
        from open_webui.models.folders import Folder
        from sqlalchemy import func, select

        async with get_async_db_context() as db:
            rows = (
                await db.execute(
                    select(Folder.id, Folder.name).where(
                        Folder.id.in_(readable), func.lower(Folder.name) == folder.strip().lower()
                    )
                )
            ).all()
        if not rows:
            raise ValueError(f'No folder named "{folder}" that you can open')
        if len(rows) > 1:
            raise ValueError(f'More than one folder is named "{folder}"; rename one to tell them apart')
        folder_id = rows[0].id
    elif chat and chat.folder_id:
        folder_id = chat.folder_id
    return user, readable, folder_id, chat


async def _find_task(readable, folder_id: str | None, number, chat):
    from open_webui.models.tasks import Tasks

    if number in (None, ''):
        if chat and chat.task_id:
            task = await Tasks.get_task_by_id(chat.task_id)
            if task:
                return task
        raise ValueError('Give the task number')
    if not folder_id:
        raise ValueError('Give the folder the task is in')
    try:
        value = int(str(number).strip().lstrip('#'))
    except ValueError:
        raise ValueError(f'"{number}" is not a task number')
    task = await Tasks.get_task_by_number(folder_id, value)
    if task is None:
        raise ValueError(f'No task #{value} in that folder')
    return task


def _match_status(statuses: list[dict], value: str) -> str:
    text = value.strip().lower()
    for item in statuses:
        if text in (item['id'].lower(), str(item.get('name') or '').lower()):
            return item['id']
    names = ', '.join(str(item.get('name') or item['id']) for item in statuses)
    raise ValueError(f'Unknown status "{value}". This folder has: {names}')


async def _match_assignee(folder, value: str, user) -> str | None:
    from open_webui.internal.db import get_async_db_context
    from open_webui.models.tasks import Task
    from open_webui.utils.access_control.tasks import folder_user_ids
    from open_webui.utils.auth import is_verified_user
    from sqlalchemy import select

    text = value.strip().lower()
    if text in ('', 'none', 'nobody', 'unassigned'):
        return None
    if text in ('me', 'myself'):
        if not is_verified_user(user):
            raise ValueError('You cannot be assigned to this task')
        return user.id
    if not folder:
        raise ValueError(f'Give the folder to find "{value}" in')
    writers = await folder_user_ids(folder, 'write')
    if writers is None:
        result = await Users.get_users(
            filter={'query': value.strip(), 'archived': False, 'roles': ['user', 'admin']}, limit=10
        )
        candidates = result['users']
    else:
        candidates = await Users.get_users_by_user_ids(list(writers))
    matches = [u for u in candidates if is_verified_user(u) and text in (u.name.lower(), (u.email or '').lower())]
    if not matches:
        # Archived people keep their tasks, so searches still find them.
        async with get_async_db_context() as db:
            assignee_ids = await db.scalars(select(Task.assignee_id).where(Task.folder_id == folder.id).distinct())
            assignees = await Users.get_users_by_user_ids(list(assignee_ids), db=db)
        matches = [u for u in assignees if u.archived_at and text in (u.name.lower(), (u.email or '').lower())]
    if len(matches) != 1:
        raise ValueError(f'No single person named "{value}" can edit this folder')
    return matches[0].id


async def _task_summary(task, folder_name: str | None = None, statuses: list[dict] | None = None) -> dict:
    from open_webui.models.folders import Folders
    from open_webui.models.tasks import task_statuses

    if folder_name is None or statuses is None:
        folder = await Folders.get_folder_by_id(task.folder_id)
        folder_name = folder.name if folder else None
        statuses = task_statuses(folder.meta if folder else None)
    from open_webui.models.tags import Tags

    assignee = await Users.get_user_by_id(task.assignee_id) if task.assignee_id else None
    tags = (await Tags.get_tags_by_resources('task', [task.id])).get(task.id, [])
    return {
        'number': task.number,
        'folder': folder_name,
        'title': task.title,
        'status': next((item.get('name') for item in statuses if item['id'] == task.status), task.status),
        'priority': task.priority,
        'assignee': assignee.name if assignee else None,
        'due_date': task.due_date,
        'tags': [tag['name'] for tag in tags],
        'url': f'/tasks/{task.id}',
    }


async def search_tasks(
    query: str = '',
    folder: str = '',
    status: str = '',
    assignee: str = '',
    tag: str = '',
    count: int = 10,
    __user__: dict = None,
    __chat_id__: str = None,
) -> str:
    """
    Search tasks in folders the user can open. Each task has a number within its folder, like #12.

    :param query: Words in the title, or a task number like "#12"; empty lists recent tasks
    :param folder: Folder name to search in; empty searches the chat's folder, or every folder outside one
    :param status: Status category to keep: backlog, todo, in_progress, waiting, done or canceled
    :param assignee: Person's name or email, "me", or "none" for unassigned
    :param tag: Tag name to keep, like "bug"
    :param count: Maximum number of tasks to return (default: 10)
    :return: JSON list of tasks with number, folder, title, status, priority, assignee, due date and tags
    """
    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})
    try:
        from open_webui.models.folders import Folders
        from open_webui.models.tags import get_tag_id
        from open_webui.models.tasks import STATUS_GLYPHS, Tasks

        status = (status or '').strip().lower()
        if status and status not in STATUS_GLYPHS:
            return JSONCodec.dumps({'error': f'status must be one of: {", ".join(STATUS_GLYPHS)}'})
        user, readable, folder_id, _ = await _task_context(__user__['id'], __chat_id__, folder)
        assignee_ids = None
        if assignee and assignee.strip():
            target = await Folders.get_folder_by_id(folder_id) if folder_id else None
            assignee_ids = [await _match_assignee(target, assignee, user) or 'none']
        page = await Tasks.get_tasks(
            readable,
            folder_id=folder_id,
            assignee_ids=assignee_ids,
            categories=[status] if status else None,
            tag_ids=[get_tag_id(tag)] if tag.strip() else None,
            search=query,
            limit=max(1, min(count, 50)),
        )
        return JSONCodec.dumps([await _task_summary(task) for task in page['tasks']])
    except ValueError as e:
        return JSONCodec.dumps({'error': str(e)})
    except Exception as e:
        log.exception(f'search_tasks error: {e}')
        return JSONCodec.dumps({'error': str(e)})


class TaskFields(BaseModel, extra='forbid'):
    title: str | None = Field(None, description='Short title.')
    description: str | None = Field(None, description='Details, in markdown; on update replaces the old ones.')
    status: str | None = Field(
        None,
        description='Status name from the folder\'s workflow, like "Backlog" or "Done"; a new task starts in Todo.',
    )
    priority: str | None = Field(None, description='urgent, high, medium or low; empty clears it.')
    assignee: str | None = Field(
        None, description='Person who can edit the folder, by name or email, or "me"; empty unassigns.'
    )
    due_date: str | None = Field(None, description='Due date as YYYY-MM-DD; empty clears it.')
    tags: str | None = Field(
        None, description='Tag names separated by commas, like "bug, frontend"; replaces the tags, empty removes them.'
    )


async def manage_task(
    method: Literal['view', 'create', 'update'],
    number: Optional[str] = None,
    folder: str = '',
    task: TaskFields = None,
    __request__: Request = None,
    __user__: dict = None,
    __chat_id__: str = None,
) -> str:
    """
    View, create or change a task. Each task has a number within its folder, like #12.
    view: the task with its description. create: follow-up work the user wants tracked; needs a title.
    update: only the fields given change.

    :param method: view, create or update
    :param number: The task's number in its folder, like "12" or "#12"; empty means the task this chat is for. Not for create.
    :param folder: The task's folder name; empty means the chat's folder
    :param task: Fields to set on create or update
    :return: JSON task with number, folder, title, status, priority, assignee, due date, tags and link; view adds the description
    """
    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})
    try:
        from open_webui.internal.db import get_async_db_context
        from open_webui.models.folders import Folders
        from open_webui.models.tags import Tags
        from open_webui.models.tasks import TASK_PRIORITIES, TaskForm, Tasks, TaskUpdateForm, task_statuses
        from open_webui.routers.tasks import notify_assignee, notify_task_change
        from open_webui.utils.access_control.folders import has_folder_access
        from open_webui.utils.access_control.tasks import has_task_access
        from open_webui.utils.auth import is_verified_user

        task = TaskFields.model_validate(task or {})
        user, readable, folder_id, chat = await _task_context(__user__['id'], __chat_id__, folder)

        if method == 'create':
            if not task.title:
                return JSONCodec.dumps({'error': 'Give the task a title'})
            if not folder_id:
                return JSONCodec.dumps({'error': 'Give the folder to create the task in'})
            target = await Folders.get_folder_by_id(folder_id)
            if not target or not await has_folder_access(user.id, target, 'write', None):
                return JSONCodec.dumps({'error': 'You cannot add tasks to that folder'})
            statuses = task_statuses(target.meta)
            priority = (task.priority or '').strip().lower()
            if priority and priority not in TASK_PRIORITIES:
                return JSONCodec.dumps({'error': 'Priority must be urgent, high, medium or low'})
            form = TaskForm(
                folder_id=folder_id,
                title=task.title,
                description=task.description or None,
                status=_match_status(statuses, task.status) if (task.status or '').strip() else None,
                priority=priority or None,
                assignee_id=await _match_assignee(target, task.assignee, user)
                if (task.assignee or '').strip()
                else None,
                due_date=(task.due_date or '').strip() or None,
                tags=(task.tags or '').split(','),
            )
            if form.assignee_id and not is_verified_user(await Users.get_user_by_id(form.assignee_id)):
                return JSONCodec.dumps({'error': f'No single person named "{task.assignee}" can edit this folder'})
            saved = await Tasks.insert_new_task(user.id, form, statuses)
            if form.tags:
                await Tags.set_resource_tags('task', saved.id, form.tags, target.user_id)
            if __request__ is not None:
                await publish_event(
                    __request__,
                    EVENTS.TASK_CREATED,
                    actor=user,
                    subject_id=saved.id,
                    data={'title': saved.title, 'folder_id': saved.folder_id, 'number': saved.number},
                )
            await notify_assignee(saved, user.id)
            async with get_async_db_context() as db:
                await notify_task_change(saved, user.id, db)
            return JSONCodec.dumps(await _task_summary(saved, target.name, statuses))

        saved = await _find_task(readable, folder_id, number, chat)
        if method == 'view':
            if not await has_task_access(user.id, saved, 'read'):
                return JSONCodec.dumps({'error': 'Task not found'})
            return JSONCodec.dumps({**await _task_summary(saved), 'description': saved.description})

        if not await has_task_access(user.id, saved, 'write'):
            return JSONCodec.dumps({'error': 'You cannot change that task'})
        target = await Folders.get_folder_by_id(saved.folder_id)
        statuses = task_statuses(target.meta if target else None)
        changes = {}
        if task.title is not None:
            changes['title'] = task.title
        if task.description is not None:
            changes['description'] = task.description or None
        if task.status is not None:
            changes['status'] = _match_status(statuses, task.status)
        if task.priority is not None:
            value = task.priority.strip().lower() or None
            if value is not None and value not in TASK_PRIORITIES:
                return JSONCodec.dumps({'error': 'Priority must be urgent, high, medium or low'})
            changes['priority'] = value
        if task.assignee is not None:
            changes['assignee_id'] = await _match_assignee(target, task.assignee, user)
        if task.due_date is not None:
            changes['due_date'] = task.due_date.strip() or None
        form = TaskUpdateForm(**changes)
        if form.assignee_id and not is_verified_user(await Users.get_user_by_id(form.assignee_id)):
            return JSONCodec.dumps({'error': f'No single person named "{task.assignee}" can edit this folder'})
        previous_assignee = saved.assignee_id
        saved = await Tasks.update_task(saved.id, user.id, form.model_dump(include=set(changes)), statuses)
        if task.tags is not None and target:
            # The same checks as a new task's tags; they're the folder owner's.
            names = TaskForm(folder_id=saved.folder_id, title=saved.title, tags=task.tags.split(',')).tags
            await Tags.set_resource_tags('task', saved.id, names, target.user_id)
        if __request__ is not None:
            await publish_event(
                __request__,
                EVENTS.TASK_UPDATED,
                actor=user,
                subject_id=saved.id,
                data={'title': saved.title, 'folder_id': saved.folder_id, 'number': saved.number},
            )
        if saved.assignee_id and saved.assignee_id != previous_assignee:
            await notify_assignee(saved, user.id)
        async with get_async_db_context() as db:
            await notify_task_change(saved, user.id, db)
        return JSONCodec.dumps(await _task_summary(saved, target.name if target else None, statuses))
    except ValueError as e:
        return JSONCodec.dumps({'error': str(e)})
    except Exception as e:
        log.exception(f'manage_task error: {e}')
        return JSONCodec.dumps({'error': str(e)})


# Calendar tools


MAX_CALENDAR_RANGE_END_NS = 2**63 - 1


def _get_user_tz(user_dict: dict):
    """Get the user's timezone as a ZoneInfo, falling back to UTC."""
    from zoneinfo import ZoneInfo

    tz_name = None
    if user_dict:
        tz_name = user_dict.get('timezone')
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except Exception:
            pass
    return ZoneInfo('UTC')


def _dt_to_ns(dt_str: str, tz) -> int:
    """Convert a datetime string to nanoseconds since epoch, interpreting in the given timezone."""
    from datetime import datetime

    dt = datetime.fromisoformat(dt_str)
    # If naive (no timezone info), localize to user's timezone
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return int(dt.timestamp() * 1_000) * 1_000_000


def _ns_to_dt(ns: int, tz) -> str:
    """Convert nanoseconds since epoch to a datetime string in the given timezone."""
    from datetime import datetime

    seconds = ns / 1_000_000_000
    dt = datetime.fromtimestamp(seconds, tz=tz)
    return dt.strftime('%Y-%m-%d %H:%M')


def _event_to_dict(event, tz) -> dict:
    """Convert a calendar event model to a human-friendly dict with local timestamps."""
    alert_minutes = None
    if event.meta and 'alert_minutes' in event.meta:
        alert_minutes = event.meta['alert_minutes']
    return {
        'id': event.id,
        'calendar_id': event.calendar_id,
        'title': event.title,
        'description': event.description or '',
        'start': _ns_to_dt(event.start_at, tz),
        'end': _ns_to_dt(event.end_at, tz) if event.end_at else None,
        'all_day': event.all_day,
        'rrule': event.rrule,
        'location': event.location or '',
        'reminder_minutes': alert_minutes if alert_minutes is not None else 10,
        'color': event.color,
        'is_cancelled': event.is_cancelled,
    }


async def list_calendars(
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    List the calendars the user can see, including ones shared with them.
    Pass a calendar's id as calendar_id to create an event outside the default calendar.

    :return: JSON list of calendars with id, name, color, is_default, and writable (whether events can be added)
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.access_grants import AccessGrants
        from open_webui.models.calendar import Calendars

        user_id = __user__.get('id')
        calendars = await Calendars.get_calendars_by_user(user_id)
        writable_ids = await AccessGrants.get_accessible_resource_ids(
            user_id=user_id,
            resource_type='calendar',
            resource_ids=[c.id for c in calendars if c.user_id != user_id],
            permission='write',
        )

        return JSONCodec.dumps(
            {
                'calendars': [
                    {
                        'id': c.id,
                        'name': c.name,
                        'color': c.color,
                        'is_default': c.is_default,
                        'writable': (c.user_id == user_id or __user__.get('role') == 'admin' or c.id in writable_ids)
                        and (not (source := (c.data or {}).get('source')) or source.get('type') == 'caldav'),
                    }
                    for c in calendars
                ]
            },
            ensure_ascii=False,
        )
    except Exception as e:
        log.exception(f'list_calendars error: {e}')
        return JSONCodec.dumps({'error': str(e)})


async def search_calendar_events(
    query: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    count: int = 10,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Search calendar events, reminders, and scheduled items by text and/or date range.
    Helpful for finding upcoming events, reminders, or schedule items.

    :param query: Search text to match against event title, description, or location (optional)
    :param start: Only return events starting at or after this datetime, e.g. "2026-04-20 00:00" (optional)
    :param end: Only return events starting before this datetime, e.g. "2026-04-27 00:00" (optional)
    :param count: Maximum number of events to return (default: 10)
    :return: JSON list of matching events with id, title, description, start, end, rrule, calendar_id, location. With start or end, a repeating event is listed once per occurrence in the range.
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from open_webui.models.calendar import CalendarEvents, CalendarEventUserResponse
        from open_webui.utils.calendar import expand_recurring_event
        from open_webui.utils.recurrence import RecurrenceEvaluationTimeout, evaluate_recurrence

        user_id = __user__.get('id')
        tz = _get_user_tz(__user__)

        if isinstance(count, str):
            try:
                count = int(count)
            except ValueError:
                count = 10

        if start or end:
            # Date range query — use get_events_by_range
            try:
                start_ns = _dt_to_ns(start, tz) if start else 0
            except (ValueError, TypeError) as e:
                return JSONCodec.dumps({'error': f'Invalid start datetime: {e}'})

            try:
                end_ns = _dt_to_ns(end, tz) if end else MAX_CALENDAR_RANGE_END_NS
            except (ValueError, TypeError) as e:
                return JSONCodec.dumps({'error': f'Invalid end datetime: {e}'})

            items = []
            for event in await CalendarEvents.get_events_by_range(
                user_id=user_id,
                start=start_ns,
                end=end_ns,
            ):
                if not event.rrule:
                    items.append(event)
                    continue
                try:
                    # An imported event repeats in its own timezone.
                    instances = await evaluate_recurrence(
                        expand_recurring_event,
                        event.model_dump(),
                        start_ns,
                        end_ns,
                        (event.data or {}).get('tzid') or __user__.get('timezone'),
                    )
                except RecurrenceEvaluationTimeout:
                    log.warning(f'Timed out expanding RRULE for event {event.id}: {event.rrule}')
                    instances = [event.model_dump()]
                items.extend(CalendarEventUserResponse(**{**inst, 'user': event.user}) for inst in instances)
            items.sort(key=lambda e: e.start_at)

            # Apply text filter if query is also provided
            if query:
                q = query.lower()
                items = [
                    e
                    for e in items
                    if q in (e.title or '').lower()
                    or q in (e.description or '').lower()
                    or q in (e.location or '').lower()
                ]

            events = [_event_to_dict(item, tz) for item in items[:count]]
            return JSONCodec.dumps(
                {'events': events, 'total': len(items)},
                ensure_ascii=False,
            )
        else:
            # Text-only search
            result = await CalendarEvents.search_events(
                user_id=user_id,
                query=query,
                skip=0,
                limit=count,
            )

            events = [_event_to_dict(item, tz) for item in result.items]
            return JSONCodec.dumps(
                {'events': events, 'total': result.total},
                ensure_ascii=False,
            )
    except Exception as e:
        log.exception(f'search_calendar_events error: {e}')
        return JSONCodec.dumps({'error': str(e)})


class CalendarEventFields(BaseModel, extra='forbid'):
    title: str | None = Field(None, description='Event or reminder title, e.g. "Team standup", "Take medicine".')
    start: str | None = Field(None, description='Start in the user\'s local time, e.g. "2026-04-20 09:00".')
    end: str | None = Field(
        None, description="End in the user's local time; omit for reminders or point-in-time events."
    )
    description: str | None = Field(None, description='Description or notes.')
    calendar_id: str | None = Field(None, description='The calendar it is in; omit on create for the default.')
    all_day: bool | None = Field(None, description='Whether it lasts all day.')
    location: str | None = Field(None, description='Location.')
    reminder_minutes: int | None = Field(
        None, description='Minutes before to notify (default 10); 0 for "at time of event", -1 for no notification.'
    )
    rrule: str | None = Field(
        None,
        description=(
            'Repeat rule in RFC 5545 RRULE form without DTSTART, e.g. "FREQ=WEEKLY;BYDAY=MO,WE" or "FREQ=YEARLY"; '
            'occurrences start from start. On update, an empty string stops repeating.'
        ),
    )
    is_cancelled: bool | None = Field(None, description='Update only: true cancels the event.')


async def manage_calendar_event(
    method: Literal['create', 'update', 'delete'],
    id: str = None,
    event: CalendarEventFields = None,
    __request__: Request = None,
    __user__: dict = None,
) -> str:
    """
    Create, update or delete a calendar event, reminder, or alarm.
    Use create when the user wants to schedule an event, set a reminder, create an alarm, or says things like
    "remind me", "don't let me forget", "notify me at", or "add to my calendar".
    For simple reminders, give only title and start and set reminder_minutes to 0.
    update changes only the fields given; for a repeating event, changes apply to every occurrence. delete is permanent.

    :param method: create, update or delete
    :param id: The event's ID, for update and delete
    :param event: Fields to set on create or update; create needs title and start
    :return: JSON with the event details including id
    """
    if __request__ is None:
        return JSONCodec.dumps({'error': 'Request context not available'})

    if not __user__:
        return JSONCodec.dumps({'error': 'User context not available'})

    try:
        from types import SimpleNamespace

        from open_webui.models.calendar import CalendarEventForm, CalendarEvents, CalendarEventUpdateForm, Calendars
        from open_webui.routers.calendar import _check_event_write_access
        from open_webui.utils.calendar import caldav_delete_event, caldav_save_event

        user_id = __user__.get('id')
        tz = _get_user_tz(__user__)
        event = CalendarEventFields.model_validate(event or {})

        saved = None
        if method == 'create':
            if not event.title or not event.start:
                return JSONCodec.dumps({'error': 'create needs title and start'})
            calendar_id = event.calendar_id
            if not calendar_id:
                # Calendars shared with the user are listed too; the default is one the user owns.
                calendars = [c for c in await Calendars.get_calendars_by_user(user_id) if c.user_id == user_id]
                default_cal = next((c for c in calendars if c.is_default), None) or next(iter(calendars), None)
                if not default_cal:
                    return JSONCodec.dumps({'error': 'No calendars found. Cannot create event.'})
                calendar_id = default_cal.id
        else:
            saved = await CalendarEvents.get_event_by_id(id) if id else None
            if not saved:
                return JSONCodec.dumps({'error': 'Event not found'})
            calendar_id = saved.calendar_id

        user = SimpleNamespace(**__user__)
        await _check_event_write_access(calendar_id, user)
        if method == 'update' and event.calendar_id and event.calendar_id != calendar_id:
            # Moving it needs write access to the new calendar too.
            await _check_event_write_access(event.calendar_id, user)

        if method == 'delete':
            await caldav_delete_event(saved)
            if not await CalendarEvents.delete_event_by_id(saved.id):
                return JSONCodec.dumps({'error': 'Failed to delete event'})
            return JSONCodec.dumps(
                {'status': 'success', 'message': f'Event "{saved.title}" deleted'}, ensure_ascii=False
            )

        # Datetimes are in the user's timezone.
        try:
            start_ns = _dt_to_ns(event.start, tz) if event.start else None
        except (ValueError, TypeError) as e:
            return JSONCodec.dumps({'error': f'Invalid start datetime: {e}. Use format like "2026-04-20 09:00"'})
        try:
            end_ns = _dt_to_ns(event.end, tz) if event.end else None
        except (ValueError, TypeError) as e:
            return JSONCodec.dumps({'error': f'Invalid end datetime: {e}. Use format like "2026-04-20 10:00"'})

        if method == 'create':
            if end_ns is None and not event.all_day:
                # Default to 1 hour duration
                end_ns = start_ns + 3_600_000_000_000
            form = CalendarEventForm(
                calendar_id=calendar_id,
                title=event.title,
                description=event.description,
                start_at=start_ns,
                end_at=end_ns,
                all_day=bool(event.all_day),
                location=event.location,
                rrule=event.rrule or None,
                meta={'alert_minutes': event.reminder_minutes if event.reminder_minutes is not None else 10},
            )
            # A CalDAV calendar's server gets the event first.
            if (data := await caldav_save_event(None, form.model_dump())) is not None:
                form.data = data
            result = await CalendarEvents.insert_new_event(user_id, form)
        else:
            update_fields = {
                'calendar_id': event.calendar_id or None,
                'title': event.title,
                'description': event.description,
                'start_at': start_ns,
                'end_at': end_ns,
                'all_day': event.all_day,
                'location': event.location,
                'is_cancelled': event.is_cancelled,
                'rrule': event.rrule,
                'meta': {'alert_minutes': event.reminder_minutes} if event.reminder_minutes is not None else None,
            }
            update_fields = {k: v for k, v in update_fields.items() if v is not None}
            if event.rrule == '':
                update_fields['rrule'] = None
            form = CalendarEventUpdateForm(**update_fields)
            if (data := await caldav_save_event(saved, form.model_dump(exclude_unset=True))) is not None:
                form.data = data
            result = await CalendarEvents.update_event_by_id(saved.id, form)
        if not result:
            return JSONCodec.dumps({'error': f'Failed to {method} event'})

        return JSONCodec.dumps({'status': 'success', **_event_to_dict(result, tz)}, ensure_ascii=False)
    except HTTPException as e:
        return JSONCodec.dumps({'error': e.detail})
    except ValueError as e:
        return JSONCodec.dumps({'error': str(e)})
    except Exception as e:
        log.exception(f'manage_calendar_event error: {e}')
        return JSONCodec.dumps({'error': str(e)})
