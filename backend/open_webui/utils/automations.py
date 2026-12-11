"""
Automation utilities and unified scheduler.

RRULE helpers, scheduler worker loop, and execution logic.
Follows the utils/<feature>.py pattern (cf. utils/channels.py, utils/task.py).

The scheduler_worker_loop handles all time-based background work:
  - Automation execution (claim_due → execute)
  - Calendar event alerts (upcoming events → socket + webhook notifications)
  - One-shot chat timers

Environment:
    SCHEDULER_POLL_INTERVAL             – seconds between polls (default: 10)
    TIMER_POLL_INTERVAL                 – seconds between timer polls (default: 1)
    CALENDAR_ALERT_LOOKAHEAD_MINUTES   – default alert window (default: 5)
"""

import ast
import asyncio
import copy
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from open_webui.utils.machines import automation_machine_of, machine_id_of
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, build_event, publish_event
from open_webui.internal.db import get_async_db
from open_webui.models.automations import AutomationCodeResult, AutomationModel, AutomationRuns, Automations
from open_webui.models.chats import ChatForm, Chats
from open_webui.models.config import Config
from open_webui.models.folders import Folders
from open_webui.utils.access_control.folders import has_folder_write_access
from open_webui.models.messages import MessageForm
from open_webui.models.users import Users
from open_webui.utils.auth import create_token
from open_webui.utils.misc import parse_duration
from open_webui.utils.models import get_all_models
from open_webui.utils.recurrence import (
    _resolve_tz,
    next_n_runs_ns,
    next_run_ns,
    rrule_interval_seconds,
    localize_rrule,
    validate_rrule,
)
from open_webui.utils.prompt_variables import fill_variables
from open_webui.utils.task import prompt_template
from open_webui.utils.agents.discovery import get_models as get_agent_models
from open_webui.utils.machines import (
    can_use_machine,
    get_folder_machine,
    get_folder_machine_mismatch,
    initialize_machine_directory,
    resolve_machine_connection,
)
from pydantic_monty import AsyncMonty
from open_webui.socket.main import get_event_emitter
from open_webui.utils.tool_approval import pending_tool_calls

log = logging.getLogger(__name__)

SCHEDULER_POLL_INTERVAL = int(os.getenv('SCHEDULER_POLL_INTERVAL', os.getenv('AUTOMATION_POLL_INTERVAL', '10')))
TIMER_POLL_INTERVAL = int(os.getenv('TIMER_POLL_INTERVAL', '1'))
CALENDAR_ALERT_LOOKAHEAD_MINUTES = int(os.getenv('CALENDAR_ALERT_LOOKAHEAD_MINUTES', '10'))


# Schedule


async def schedule_next_run(data: dict, tz: str = None) -> Optional[int]:
    runs = [await next_run_ns(t['rrule'], tz=tz) for t in data.get('triggers', []) if t['type'] == 'schedule']
    return min((run for run in runs if run), default=None)


async def schedule_next_run_at(value: str, user) -> int:
    """A next run asked for by code or a run, as the timer tool's `at` takes it, no sooner than automations may run."""
    from open_webui.utils.timers import parse_timer_at

    floor = SCHEDULER_POLL_INTERVAL
    if user.role != 'admin':
        floor = max(floor, int(await Config.get('automations.min_interval') or 0))
    return max(parse_timer_at(value), time.time_ns() + floor * 1_000_000_000)


async def schedule_next_runs(data: dict, tz: str = None) -> list[int]:
    runs = [
        run
        for t in data.get('triggers', [])
        if t['type'] == 'schedule'
        for run in await next_n_runs_ns(t['rrule'], tz=tz)
    ]
    return sorted(runs)[:5]


# Worker Loop


# Keep the old name as an alias so any stale imports still work.
async def automation_worker_loop(app) -> None:
    """Deprecated alias — use scheduler_worker_loop."""
    await scheduler_worker_loop(app)


async def scheduler_worker_loop(app) -> None:
    """Unified background scheduler for all time-based work.

    Handles:
      1. Automation execution  (ENABLE_AUTOMATIONS)
      2. Calendar event alerts (ENABLE_CALENDAR)
      3. Subscribed calendar refresh (ENABLE_CALENDAR_SUBSCRIPTIONS)

    Runs on every instance. Poll interval is configurable via
    SCHEDULER_POLL_INTERVAL env var (default: 10 seconds).
    """
    log.info(
        'Scheduler worker started (timer poll interval: %ss, scheduler poll interval: %ss)',
        TIMER_POLL_INTERVAL,
        SCHEDULER_POLL_INTERVAL,
    )
    next_scheduler_poll = 0.0

    while True:
        try:
            now = time.monotonic()
            # Timers
            try:
                from open_webui.utils.timers import claim_due_timers, execute_due_timer

                for timer_id, claim_id in await claim_due_timers(int(time.time_ns()), limit=10):
                    asyncio.create_task(execute_due_timer(app, timer_id, claim_id))
            except Exception:
                log.exception('Scheduler: timer error')

            if now < next_scheduler_poll:
                await asyncio.sleep(max(1, TIMER_POLL_INTERVAL))
                continue
            # Jitter to spread automation/calendar load across instances; timers keep a tight poll.
            next_scheduler_poll = now + SCHEDULER_POLL_INTERVAL + random.uniform(0, 2)

            # Automations
            if await Config.get('automations.enable'):
                try:
                    async with get_async_db() as db:
                        batch = await Automations.claim_due(int(time.time_ns()), limit=10, db=db)
                    if batch:
                        log.info('Claimed %s due automation(s)', len(batch))
                    for automation in batch:
                        asyncio.create_task(execute_automation(app, automation, trigger='schedule'))
                except Exception:
                    log.exception('Scheduler: automation error')

            # Calendar alerts
            if await Config.get('calendar.enable'):
                try:
                    await _check_calendar_alerts(app)
                except Exception:
                    log.exception('Scheduler: calendar alert error')

                # Subscribed and CalDAV calendars
                if await Config.get('calendar.subscriptions.enable') or await Config.get('calendar.caldav.enable'):
                    try:
                        from open_webui.utils.calendar import refresh_due_subscribed_calendars

                        await refresh_due_subscribed_calendars()
                    except Exception:
                        log.exception('Scheduler: calendar subscription error')

        except Exception:
            log.exception('Scheduler worker error')

        await asyncio.sleep(max(1, TIMER_POLL_INTERVAL))


# Execute


async def _build_request(
    app,
    token: Optional[str] = None,
) -> Request:
    """Build a minimal ASGI Request for chat_completion.

    When token is provided, attach it as
    request.state.token so session-auth tool servers and terminals can
    authenticate headless scheduled runs as the automation owner.
    """
    from open_webui.utils.subagents import build_internal_request

    request = await build_internal_request(app, '/api/v1/automations/internal')
    # Ensure request.state is initialized with required attributes
    request.state.token = HTTPAuthorizationCredentials(scheme='Bearer', credentials=token) if token else None
    request.state.enable_api_keys = False
    return request


async def _resolve_model_defaults(app, model_id: str) -> dict:
    models = getattr(app.state, 'MODELS', {})
    model = models.get(model_id, {})
    meta = model.get('info', {}).get('meta', {})

    defaults = {
        'tool_ids': list(meta.get('toolIds') or []),
        'filter_ids': list(meta.get('defaultFilterIds') or []),
        'machine_id': machine_id_of(meta, 'machineId'),
    }
    defaults = {key: value for key, value in defaults.items() if value}
    default_feature_ids = meta.get('defaultFeatureIds', [])
    if not default_feature_ids:
        return defaults

    capabilities = meta.get('capabilities') or {}
    features = {}

    # code_interpreter is excluded: it requires the frontend event emitter
    # and does not work in headless backend execution.
    feature_checks = {
        'web_search': await Config.get('web.search.enable'),
        'image_generation': await Config.get('image_generation.enable'),
        'video_generation': await Config.get('video_generation.enable'),
    }

    for feature_id in default_feature_ids:
        if feature_id in feature_checks:
            # Feature must be: in defaultFeatureIds + capability enabled + admin enabled
            if capabilities.get(feature_id) and feature_checks[feature_id]:
                features[feature_id] = True

    if features:
        defaults['features'] = features
    return defaults


async def validate_automation_machine(request, user, action: dict, automation_id: str | None = None):
    machine = automation_machine_of(action)
    model_id = action['model_id']
    is_agent = model_id.startswith('agent:')
    if not machine.get('server_id'):
        if is_agent:
            raise HTTPException(400, 'Select a machine for the agent.')
        return
    if machine['server_id'].startswith('template:'):
        from open_webui.utils.machines import template_connection, require_model_access

        _, template = await template_connection(user, machine['server_id'])
        scope = (template.get('data') or {}).get('scope')
        if (action.get('target') or {}).get('type') == 'channel' and (is_agent or scope == 'chat'):
            raise HTTPException(400, 'This machine requires a chat destination.')
        if scope == 'model':
            await require_model_access(user, model_id, machine['server_id'], request)
        return
    metadata = {'machine_id': machine['server_id'], 'model_id': model_id}
    if automation_id:
        metadata['automation_id'] = automation_id
    if not await resolve_machine_connection(request, user, metadata):
        raise HTTPException(400, 'The configured machine is unavailable for this automation.')
    if is_agent:
        if (action.get('target') or {}).get('type') == 'channel':
            raise HTTPException(400, 'Agent automations require a chat destination.')
        available = await get_agent_models(request, user, metadata, cwd=machine.get('cwd'))
        if not any(model['id'] == model_id for model in available):
            raise HTTPException(400, 'Agent model is unavailable on the configured machine.')


async def _execute_channel_automation(
    app,
    automation: AutomationModel,
    user,
    prompt: str,
    model_id: str,
    token: str,
    output: Optional[str] = None,
) -> None:
    target = automation.data['action'].get('target') or {}
    channel_id = target.get('channel_id')
    if not channel_id or not await Config.get('channels.enable'):
        raise ValueError('Channel not found')

    from open_webui.utils.access_control import has_permission

    if user.role != 'admin' and not await has_permission(
        user.id, 'features.channels', await Config.get('user.permissions')
    ):
        raise ValueError('Owner no longer permitted to use channels')

    model = getattr(app.state, 'MODELS', {}).get(model_id, {})
    request = await _build_request(app, token=token)

    from open_webui.models.messages import Messages
    from open_webui.routers.channels import new_message_handler

    # An ongoing thread gets this run as a reply; the first run, or a run after the thread was deleted, starts it.
    ongoing = target.get('new_thread', True) is False
    thread_id = None
    if ongoing and target.get('thread_id'):
        root = await Messages.get_message_by_id(target['thread_id'], include_thread_replies=False)
        if root and root.channel_id == channel_id and not root.parent_id:
            thread_id = root.id

    async with get_async_db() as db:
        user_message, channel = await new_message_handler(
            request,
            channel_id,
            MessageForm(
                parent_id=thread_id,
                content=prompt,
                data={},
                meta={'automation_id': automation.id},
            ),
            user,
            db,
        )
        if ongoing and not thread_id:
            await Automations.set_target_ref(automation.id, 'thread_id', user_message.id)
        reply_in_thread = ongoing or target.get('reply_in_thread', True) is not False
        response_parent_id = user_message.parent_id or (user_message.id if reply_in_thread else None)
        # Earlier runs and anyone's replies in the thread, oldest first, so this run continues from them.
        thread_history = []
        if thread_id:
            earlier = (await Messages.get_messages_by_parent_id(channel.id, thread_id, db=db))[::-1]
            names = {u.id: u.name for u in await Users.get_users_by_user_ids(list({m.user_id for m in earlier}), db=db)}
            for message in earlier:
                if message.id == user_message.id or not message.content:
                    continue
                message_model_id = (message.meta or {}).get('model_id')
                name = (
                    getattr(app.state, 'MODELS', {}).get(message_model_id, {}).get('name', message_model_id)
                    if message_model_id
                    else names.get(message.user_id, 'Unknown')
                )
                thread_history.append(f'{name}: {message.content}')
        assistant_message, channel = await new_message_handler(
            request,
            channel.id,
            MessageForm(
                parent_id=response_parent_id,
                content='',
                data={},
                meta={
                    'automation_id': automation.id,
                    'model_id': model_id,
                    'model_name': model.get('name', model_id),
                },
            ),
            user,
            db,
        )

    form_data = {
        **await _resolve_model_defaults(app, model_id),
        'model': model_id,
        'messages': [
            {
                'role': 'system',
                'content': f'You are {model.get("name", model_id)}, participating in a channel conversation. Be concise and conversational.'
                + ("\n\nHere's the thread so far:\n\n" + '\n\n'.join(thread_history) if thread_history else ''),
            },
            {'role': 'user', 'content': f'{user.name if user else "User"}: {prompt}'},
        ],
        'stream': True,
        'chat_id': f'channel:{channel.id}',
        'id': assistant_message.id,
        'session_id': f'channel:{channel.id}',
        'automation_id': automation.id,
        'background_tasks': {},
    }
    machine = automation_machine_of(automation.data['action'])
    if machine.get('server_id'):
        form_data['machine_id'] = machine['server_id']
        await initialize_machine_directory(
            request,
            user,
            {'chat_id': form_data['chat_id'], 'automation_id': automation.id, 'model_id': model_id},
            machine['server_id'],
            machine.get('cwd'),
        )
    await app.state.CHAT_COMPLETION_HANDLER(request, form_data, user=user)

    reply = await Messages.get_message_by_id(assistant_message.id, include_thread_replies=False)
    if reply and (reply.data or {}).get('error'):
        raise ValueError(str(reply.data['error']['content']))
    if not reply or not (reply.meta or {}).get('done'):
        raise ValueError('Automation reply did not complete')

    from open_webui.socket.main import sio

    await sio.emit(
        'automation:result',
        {
            'automation_id': automation.id,
            'name': automation.name,
            'chat_id': f'channel:{channel.id}',
            'message_id': assistant_message.id,
            'status': 'success',
        },
        room=f'user:{automation.user_id}',
    )

    await _record_run(request, automation.id, 'success', chat_id=f'channel:{channel.id}', output=output)
    await publish_event(
        request,
        EVENTS.AUTOMATION_RUN_COMPLETED,
        actor=user,
        subject_id=automation.id,
        data={'name': automation.name, 'channel_id': channel.id, 'message_id': assistant_message.id},
    )


_run_semaphore: asyncio.Semaphore | None = None


async def execute_automation(
    app, automation: AutomationModel, variables: Optional[dict] = None, trigger: str = 'manual'
) -> None:
    """`trigger` is what started the run: schedule, webhook or manual. A webhook's variables are its body."""
    global _run_semaphore
    max_concurrent = await Config.get('automations.max_concurrent')
    if not max_concurrent:
        return await _execute_automation(app, automation, variables, trigger)
    if _run_semaphore is None:
        _run_semaphore = asyncio.Semaphore(int(max_concurrent))
    async with _run_semaphore:
        await _execute_automation(app, automation, variables, trigger)


async def _execute_automation(
    app, automation: AutomationModel, variables: Optional[dict] = None, trigger: str = 'manual'
) -> None:
    """Execute an automation through the full chat completion pipeline.

    Creates a real chat or channel message, then calls chat_completion exactly like the frontend:
    session_id + chat_id + message_id → async task → pipeline handles everything
    (filters, model params, knowledge/RAG, tools, DB saves, webhooks).
    """
    chat = None
    code_output = None
    request = await _build_request(app)
    try:
        user = await Users.get_user_by_id(automation.user_id)
        if not user:
            await _record_run(request, automation.id, 'error', error='User not found')
            return

        # Re-gate the rehydrated owner: a demoted/deactivated or de-permissioned owner must not run.
        from open_webui.utils.access_control import has_permission

        if user.role not in ('user', 'admin') or (
            user.role != 'admin'
            and not await has_permission(user.id, 'features.automations', await Config.get('user.permissions'))
        ):
            error = 'Owner no longer permitted to run automations'
            await _record_run(request, automation.id, 'error', error=error, actor=user)
            return

        action = automation.data['action']
        model_id = action['model_id']
        try:
            expires_delta = parse_duration(str(await Config.get('automations.auth_token_expires_in', '1h')))
        except ValueError:
            expires_delta = None
        from open_webui.models.auths import Auths

        auth = await Auths.get_auth_by_id(user.id)
        if auth is None or not auth.active:
            raise ValueError('Automation owner is no longer active')
        token = create_token(
            data={'id': user.id, 'typ': 'automation', 'session_stamp': auth.session_stamp},
            expires_delta=expires_delta or timedelta(hours=1),
        )

        if not app.state.MODELS:
            await get_all_models(await _build_request(app, token=token), user=user)

        request = await _build_request(app, token=token)
        await validate_automation_machine(request, user, action, automation.id)

        if action['type'] == 'code':
            from open_webui.socket.main import sio

            # Open editors reload the state and activity when a run that sends nothing ends.
            finished = {'automation_id': automation.id, 'name': automation.name, 'status': 'success'}
            latest = await AutomationRuns.get_latest(automation.id)
            failing = latest is not None and latest.status == 'error'
            # Every run is recorded with what it printed and returned, capped like a chat tool result.
            limit = await Config.get('tools.output_max_chars')
            prints: list[str] = []
            try:
                returned = await execute_automation_code(
                    request, user, automation, trigger, variables if trigger == 'webhook' else None, prints
                )
                result = returned or AutomationCodeResult(state=automation.state)
                next_run_at = await schedule_next_run_at(result.next_run_at, user) if result.next_run_at else None
            except Exception as e:
                # A failure notifies once per streak, or every time when run by hand.
                output = ''.join(prints)[:limit] if limit else ''.join(prints)
                await _record_run(
                    request,
                    automation.id,
                    'error',
                    error=f'Code failed: {e}'[:4000],
                    actor=user,
                    output=output or None,
                    notify=not failing or trigger == 'manual',
                )
                await sio.emit('automation:result', {**finished, 'status': 'error'}, room=f'user:{automation.user_id}')
                return
            # A result without `state` keeps the saved one.
            state = result.state if 'state' in result.model_fields_set else automation.state
            code_output = ''.join(prints) + json.dumps(
                returned.model_dump(exclude_unset=True) if returned else None, default=str
            )
            code_output = code_output[:limit] if limit else code_output
            await Automations.update_state_by_id(automation.id, state, next_run_at, is_active=not result.done)
            if not result.prompt:
                await _record_run(request, automation.id, 'success', actor=user, output=code_output)
                await sio.emit('automation:result', finished, room=f'user:{automation.user_id}')
                return
            prompt = result.prompt
        else:
            prompt = fill_variables(await prompt_template(action['prompt'], user), variables, strict=False)

        target = action.get('target') or {}
        if target.get('type') == 'channel':
            await _execute_channel_automation(app, automation, user, prompt, model_id, token, code_output)
            return

        # Runs land in the automation's folder while its creator can still write there.
        folder_id = automation.folder_id
        if folder_id and not await has_folder_write_access(automation.user_id, folder_id):
            await Automations.clear_folder_ids(automation.user_id, [folder_id])
            folder_id = None

        # Generate proper UUIDs for messages (same as frontend)
        user_msg_id = str(uuid4())
        assistant_msg_id = str(uuid4())
        parent_id = None
        defaults = await _resolve_model_defaults(app, model_id)
        machine = automation_machine_of(action)
        if folder_id and await get_folder_machine_mismatch(folder_id, machine.get('server_id')):
            folder_machine = await get_folder_machine(folder_id)
            if machine.get('server_id') or await can_use_machine(user, folder_machine['machine_id']):
                machine = {'server_id': folder_machine['machine_id'], 'cwd': folder_machine['working_directory']}
        machine_id = machine.get('server_id') or defaults.get('machine_id')

        # An ongoing chat gets this run at its end; the first run, or a run after the chat was deleted, starts it.
        ongoing = target.get('new_chat', True) is False
        if ongoing and target.get('chat_id'):
            from open_webui.utils.subagents import queue_user_message

            current = await Chats.get_chat_by_id_and_user_id(target['chat_id'], automation.user_id)
            current_id = ((current.chat or {}).get('history') or {}).get('currentId') if current else None
            # While a reply runs there, the prompt waits in the chat's queue like a message sent meanwhile.
            if current_id and await queue_user_message(
                request, current.id, user, {'id': user_msg_id, 'content': prompt}, current_id
            ):
                return
            parent_id = await _append_run_to_chat(
                app, target['chat_id'], automation, prompt, model_id, machine_id, user_msg_id, assistant_msg_id
            )
            if parent_id is not False:
                chat = await Chats.get_chat_by_id(target['chat_id'])

        if chat is None:
            parent_id = None
            chat = await _insert_run_chat(
                automation, folder_id, prompt, model_id, machine_id, user_msg_id, assistant_msg_id
            )
            if chat and ongoing:
                await Automations.set_target_ref(automation.id, 'chat_id', chat.id)

        if not chat:
            error = 'Failed to create chat'
            await _record_run(request, automation.id, 'error', error=error, actor=user)
            return

        # Notify frontend to refresh chat list
        from open_webui.socket.main import sio

        await sio.emit(
            'events',
            {'chat_id': chat.id, 'message_id': user_msg_id, 'data': {'type': 'chat:list'}},
            room=f'user:{automation.user_id}',
        )

        # Build the same payload the frontend sends to /api/chat/completions
        form_data = {
            **defaults,
            'model': model_id,
            'messages': [{'role': 'user', 'content': prompt}],
            'stream': True,
            'chat_id': chat.id,
            'id': assistant_msg_id,
            # The pipeline replays an ongoing chat's earlier turns from the saved history.
            'parent_id': parent_id,
            'user_message': {
                'id': user_msg_id,
                'parentId': parent_id,
                'role': 'user',
                'content': prompt,
            },
            'session_id': f'automation:{automation.id}',
            'automation_id': automation.id,
            'background_tasks': {},
        }
        # Match the chat UI's memory preference, including inherited defaults.
        ui_settings = (user.settings.ui or {}) if user.settings else {}
        memory = ui_settings.get('memory')
        if memory is None:
            defaults = await Config.get('ui.default_interface_settings') or {}
            memory = defaults.get('memory')
        if memory is None:
            memory = await Config.get('memories.enable')
        if memory:
            form_data.setdefault('features', {})['memory'] = True
        # Tools ask for approval the way they do when the owner chats there: the chat's own mode, else their default.
        approval_mode = ((chat.chat or {}).get('params') or {}).get('tool_approval_mode') or (
            ui_settings.get('params') or {}
        ).get('tool_approval_mode')
        if approval_mode:
            form_data['params'] = {'tool_approval_mode': approval_mode}

        # Call the full chat completion pipeline (same as POST /api/chat/completions).
        # The handler reference is stored on app.state to avoid circular imports.
        request = await _build_request(app, token=token)
        if machine.get('server_id'):
            form_data['machine_id'] = machine['server_id']
            await initialize_machine_directory(
                request,
                user,
                {'chat_id': chat.id, 'automation_id': automation.id, 'model_id': model_id},
                machine['server_id'],
                machine.get('cwd'),
            )
        await app.state.CHAT_COMPLETION_HANDLER(request, form_data, user=user)

        reply = await Chats.get_message_by_id_and_message_id(chat.id, assistant_msg_id)
        if reply and reply.get('error'):
            raise ValueError(str(reply['error']['content']))
        if reply and not reply.get('done') and pending_tool_calls(reply.get('output') or []):
            # Nobody is there to approve, so close the reply instead of leaving it waiting.
            reason = 'needed approval, and nobody was there to give it'
            async with Chats.edit_message_output(chat.id, assistant_msg_id) as message:
                names = []
                for call in pending_tool_calls(message.get('output') or []):
                    call['status'] = 'rejected'
                    names.append(call.get('name') or 'A tool')
                    message['output'].append(
                        {
                            'type': 'function_call_output',
                            'id': f'fco_{call.get("call_id")}',
                            'call_id': call.get('call_id'),
                            'output': [{'type': 'input_text', 'text': f'Error: tool call {reason}.'}],
                            'status': 'rejected',
                        }
                    )
                message['done'] = True
                message['error'] = {'content': f'{", ".join(names)} {reason}.'}
            emitter = await get_event_emitter(
                {'user_id': user.id, 'chat_id': chat.id, 'message_id': assistant_msg_id}, update_db=False
            )
            if emitter:
                await emitter({'type': 'chat:active', 'data': {'active': False}})
            raise ValueError(message['error']['content'])
        if not reply or not reply.get('done'):
            raise ValueError('Automation reply did not complete')

        # Notify user
        from open_webui.socket.main import sio

        await sio.emit(
            'automation:result',
            {
                'automation_id': automation.id,
                'name': automation.name,
                'chat_id': chat.id,
                'status': 'success',
            },
            room=f'user:{automation.user_id}',
        )

        await _record_run(request, automation.id, 'success', chat_id=chat.id, output=code_output)
        await publish_event(
            request,
            EVENTS.AUTOMATION_RUN_COMPLETED,
            actor=user,
            subject_id=automation.id,
            data={'name': automation.name, 'chat_id': chat.id},
        )

    except (Exception, asyncio.CancelledError) as e:
        log.exception(f'Automation {automation.id} failed')
        error = 'Automation reply was cancelled' if isinstance(e, asyncio.CancelledError) else str(e)[:4000]
        await _record_run(
            request, automation.id, 'error', chat_id=chat.id if chat else None, error=error, output=code_output
        )
        if isinstance(e, asyncio.CancelledError):
            raise


# Code actions

# Built-ins that need a chat around them.
CHAT_TOOLS = {
    'ask_user',
    'execute_code',
    'run_program',
    'generate_image',
    'generate_video',
    'display_file',
    'write_todos',
    'timer',
    'send_message',
    'delegate_task',
    'view_skill',
    'read_skill_file',
    'grep_skill_files',
    'update_skill_files',
    'search_tools',
    'render_visualization',
}


async def get_automation_builtins(request: Request, extra_params: dict, model: Optional[dict] = None) -> dict:
    """The built-ins the owner gets in chat that work without one."""
    from open_webui.utils.tools import get_builtin_tools

    # An automation has no chat toggles; count them as on, so only the admin, the user's permissions and the model decide.
    tools = await get_builtin_tools(request, extra_params, {'web_search': True, 'memory': True}, model)
    return {name: tool for name, tool in tools.items() if name not in CHAT_TOOLS}


async def get_automation_tools(
    code: str, chat_tools: Optional[dict], saved: list[dict], request: Optional[Request] = None, user=None
) -> list[dict]:
    """The tools a program calls, as `call_tool("namespace.name", {...})` with a literal path.

    Each comes from `saved` (approved earlier), the creating chat's tools, or, for code the owner
    writes in the editor (`request` and `user` given), any tool the owner can use. Any other use of
    `call_tool` is refused, so every tool a run can reach is known when the automation is saved.
    """
    tree = ast.parse(code)
    # The sandbox (Monty) has no generators yet; say so on save rather than on the first run.
    if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(tree)):
        raise ValueError('Automation code cannot use yield (generators); build and return a list instead.')
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, 'id', None) == 'call_tool']
    direct = {id(n.func) for n in calls}
    for node in ast.walk(tree):
        name = getattr(node, 'id', None) or getattr(node, 'arg', None) or getattr(node, 'name', None)
        if isinstance(node, ast.alias):
            name = node.asname or node.name
        if name == 'call_tool' and id(node) not in direct:
            raise ValueError('call_tool can only be called directly, as call_tool("namespace.name", {...}).')

    available = {f'{t["namespace"]}.{t["name"]}': t for t in saved}
    for key, tool in (chat_tools or {}).items():
        if tool.get('type') == 'mcp':
            # The chat's key flattens server and tool; the client still has both.
            client = tool['client']
            name = next(
                (
                    n
                    for n in client.tool_definitions
                    if re.sub(r'[^a-zA-Z0-9_-]', '_', f'{client.server_name}_{n}') == key
                ),
                None,
            )
            if name is None:
                continue
            pair, source = (client.server_name, name), {'type': 'mcp', 'server_id': client.server_name}
        elif tool.get('type') == 'terminal':
            pair, source = ('machine', key), {'type': 'machine'}
        elif tool.get('type') == 'builtin':
            if key in CHAT_TOOLS:
                continue
            pair, source = ('builtin', key), {'type': 'builtin'}
        else:
            pair, source = (tool['tool_id'], key), {'type': 'tool', 'tool_id': tool['tool_id']}
        available.setdefault(
            f'{pair[0]}.{pair[1]}', {'namespace': pair[0], 'name': pair[1], 'source': {**source, 'name': pair[1]}}
        )

    tools = {}
    builtins = None
    for call in calls:
        path = call.args[0] if call.args else None
        if not (isinstance(path, ast.Constant) and isinstance(path.value, str)):
            raise ValueError('call_tool needs a literal path, as call_tool("gmail.search_emails", {...}).')
        path = path.value
        if path not in available and request is not None:
            from open_webui.utils.oauth import get_system_oauth_token
            from open_webui.utils.tools import connect_mcp_server, get_tools

            extra_params = {
                '__user__': user.model_dump(),
                '__request__': request,
                '__metadata__': {},
                '__event_emitter__': None,
                '__event_call__': None,
                '__oauth_token__': await get_system_oauth_token(request, user),
            }
            # A namespace may itself contain dots, so try each split, shortest namespace first.
            parts = path.split('.')
            for i in range(1, len(parts)):
                namespace, name = '.'.join(parts[:i]), '.'.join(parts[i:])
                source = None
                if namespace == 'machine':
                    source = {'type': 'machine'}
                elif namespace == 'builtin':
                    builtins = builtins or await get_automation_builtins(request, extra_params)
                    source = {'type': 'builtin'} if name in builtins else None
                elif name in await get_tools(request, [namespace], user, extra_params):
                    source = {'type': 'tool', 'tool_id': namespace}
                elif connected := await connect_mcp_server(request, namespace, user, extra_params):
                    client, _ = connected
                    if name in client.tool_definitions:
                        source = {'type': 'mcp', 'server_id': namespace}
                    await client.disconnect()
                if source:
                    available[path] = {'namespace': namespace, 'name': name, 'source': {**source, 'name': name}}
                    break
        if path not in available and request is not None:
            raise ValueError(f'No tool "{path}" you can use.')
        if path not in available:
            choices = ', '.join(f'"{p}"' for p in sorted(available)) or 'none'
            raise ValueError(f'No tool "{path}" in this chat. Available: {choices}.')
        tools[path] = available[path]
    return list(tools.values())


async def execute_automation_code(
    request: Request,
    user,
    automation: AutomationModel,
    trigger: str,
    event: Optional[dict] = None,
    prints: Optional[list[str]] = None,
) -> Optional[AutomationCodeResult]:
    """Run a code action once in the Monty sandbox. It reaches nothing but the tools it was approved for.

    What the program prints is appended to `prints`, kept even when the run fails.
    """
    from open_webui.utils.oauth import get_system_oauth_token
    from open_webui.utils.tools import connect_mcp_server, get_machine_tools, get_tools

    action = automation.data['action']
    approved = {f'{t["namespace"]}.{t["name"]}': t['source'] for t in action.get('tools', [])}
    machine = automation_machine_of(action)
    extra_params = {
        '__user__': user.model_dump(),
        '__request__': request,
        '__metadata__': {
            'automation_id': automation.id,
            'model_id': action['model_id'],
            'machine_id': machine.get('server_id'),
        },
        '__event_emitter__': None,
        '__event_call__': None,
        '__oauth_token__': await get_system_oauth_token(request, user),
    }

    async def call_tool(path: str, arguments: Optional[dict] = None):
        source = approved.get(path)
        if source is None:
            raise ValueError(f'Tool "{path}" was not approved for this automation.')
        arguments = arguments or {}
        if source['type'] == 'mcp':
            connected = await connect_mcp_server(request, source['server_id'], user, extra_params)
            if not connected:
                raise ValueError(f'MCP server {source["server_id"]} is not available.')
            client, _ = connected
            try:
                raw = await client.call_tool_raw(source['name'], arguments)
            finally:
                await client.disconnect()
            texts = [item['text'] for item in raw.get('content', []) if item.get('type') == 'text']
            if raw.get('isError'):
                raise ValueError('\n'.join(texts) or 'The MCP tool returned an error.')
            if raw.get('structuredContent') is not None:
                return raw['structuredContent']
            result = '\n'.join(texts)
        else:
            if source['type'] == 'machine':
                if not machine.get('server_id'):
                    raise ValueError(f'Tool "{path}" needs a machine; choose one in the automation\'s Machine row.')
                tools = await get_machine_tools(request, machine.get('server_id'), user, extra_params)
                tools = tools[0] if isinstance(tools, tuple) else tools
            elif source['type'] == 'builtin':
                model = getattr(request.app.state, 'MODELS', {}).get(action['model_id'])
                tools = await get_automation_builtins(request, extra_params, model)
            else:
                tools = await get_tools(request, [source['tool_id']], user, extra_params)
            if not tools or source['name'] not in tools:
                raise ValueError(f'Tool "{path}" is not available.')
            # Automations always wait for command output; a command that times out fails the call.
            if source['type'] == 'machine' and source['name'] == 'run_command':
                max_wait = min(timeout, 300)
                raw_wait = arguments.get('wait')
                wait = (
                    min(raw_wait, max_wait)
                    if isinstance(raw_wait, (int, float)) and not isinstance(raw_wait, bool) and raw_wait > 0
                    else max_wait
                )
                arguments = {**arguments, 'wait': wait, 'run_in_background': False}
            result = await tools[source['name']]['callable'](**arguments)
            result = result[0] if isinstance(result, tuple) else result
            if source['type'] == 'machine' and source['name'] == 'run_command':
                if result.get('error'):
                    raise ValueError(result['error'])
                if result.get('status') == 'running':
                    await tools['kill_process']['callable'](process_id=result['id'])
                    raise ValueError(f'Command still running after {arguments["wait"]:g}s; stopped.')
                # The shape of OpenCode's shell result: one output string with stdout and stderr together.
                result = {
                    'output': ''.join(item.get('data', '') for item in result.get('output', [])),
                    'exit_code': result.get('exit_code'),
                }
        if isinstance(result, str):
            try:
                return json.loads(result)
            except ValueError:
                return result
        # Values cross into the sandbox as JSON.
        return json.loads(json.dumps(result, default=str))

    # At most AUTOMATION_CODE_TIMEOUT, and done before its next scheduled run.
    intervals = [
        await rrule_interval_seconds(t['rrule']) for t in automation.data['triggers'] if t['type'] == 'schedule'
    ]
    timeout = min([float(await Config.get('automations.code_timeout')), *(i for i in intervals if i)])
    zone = _resolve_tz(user.timezone)
    async with AsyncMonty() as pool:
        async with pool.checkout(limits={'max_feed_duration_secs': timeout}) as session:
            value = await session.feed_run(
                action['code'],
                inputs={
                    'state': automation.state,
                    'args': action.get('args'),
                    'now': (datetime.now(zone) if zone else datetime.now().astimezone()).isoformat(),
                    'trigger': {'type': trigger},
                    'event': event,
                },
                external_lookup={'call_tool': call_tool},
                print_callback=None if prints is None else lambda _stream, text: prints.append(text),
            )
    return None if value is None else AutomationCodeResult.model_validate(value)


# Internals


async def _insert_run_chat(
    automation,
    folder_id,
    prompt: str,
    model_id: str,
    machine_id: str | None,
    user_msg_id: str,
    assistant_msg_id: str,
):
    """A new chat holding this run's prompt and its pending reply."""
    return await Chats.insert_new_chat(
        str(uuid4()),
        automation.user_id,
        ChatForm(
            folder_id=folder_id,
            chat={
                'title': automation.name,
                'models': [model_id],
                'machine_id': machine_id,
                'history': {
                    'currentId': assistant_msg_id,
                    'messages': {
                        user_msg_id: {
                            'id': user_msg_id,
                            'parentId': None,
                            'role': 'user',
                            'content': prompt,
                            'childrenIds': [assistant_msg_id],
                            'timestamp': int(time.time()),
                            'models': [model_id],
                        },
                        assistant_msg_id: {
                            'id': assistant_msg_id,
                            'parentId': user_msg_id,
                            'role': 'assistant',
                            'content': '',
                            'done': False,
                            'model': model_id,
                            'childrenIds': [],
                            'timestamp': int(time.time()),
                        },
                    },
                },
                'messages': [
                    {'role': 'user', 'content': prompt},
                ],
                'meta': {'automation_id': automation.id},
            },
        ),
        internal_meta={'automation_id': automation.id},
    )


async def _append_run_to_chat(
    app,
    chat_id: str,
    automation,
    prompt: str,
    model_id: str,
    machine_id: str | None,
    user_msg_id: str,
    assistant_msg_id: str,
):
    """Add this run's prompt and its pending reply at the end of the ongoing chat.

    Returns the message the prompt follows, or False when the chat is gone or no longer the owner's.
    """
    from open_webui.models.chat_messages import ChatMessages
    from open_webui.utils.subagents import _parent_locks

    async with _parent_locks.setdefault(chat_id, asyncio.Lock()):
        async with Chats._chat_transaction(chat_id) as (session, chat):
            if not chat or chat.user_id != automation.user_id:
                return False
            chat_data = copy.deepcopy(chat.chat or {})
            # The chat must name the machine the run uses; a directory belongs to the machine it was set on.
            if machine_id and machine_id_of(chat_data) != machine_id:
                chat_data.pop('terminal_id', None)  # former name
                chat_data.pop('working_directory', None)
                chat_data['machine_id'] = machine_id
            messages = await ChatMessages.get_messages_map_by_chat_id(chat_id, db=session) or {}
            current_id = chat.current_message_id
            parent_id = Chats._last_descendant_id(messages, current_id) if current_id in messages else None
            now = int(time.time())
            user_message = {
                'id': user_msg_id,
                'parentId': parent_id,
                'childrenIds': [assistant_msg_id],
                'role': 'user',
                'content': prompt,
                'models': [model_id],
                'meta': {'automation_id': automation.id},
                'timestamp': now,
            }
            assistant_message = {
                'id': assistant_msg_id,
                'parentId': user_msg_id,
                'childrenIds': [],
                'role': 'assistant',
                'content': '',
                'done': False,
                'model': model_id,
                'timestamp': now,
            }
            chat.chat = chat_data
            chat.current_message_id = assistant_msg_id
            chat.updated_at = now
            await ChatMessages.upsert_message(user_msg_id, chat_id, automation.user_id, user_message, db=session)
            await ChatMessages.upsert_message(
                assistant_msg_id, chat_id, automation.user_id, assistant_message, db=session
            )
            if parent_id:
                parent = messages[parent_id]
                parent.setdefault('childrenIds', []).append(user_msg_id)
                await ChatMessages.upsert_message(
                    parent_id, chat_id, parent.get('user_id') or chat.user_id, parent, db=session
                )
        return parent_id


async def _check_calendar_alerts(app) -> None:
    """Check for upcoming calendar events and send alert notifications.

    De-duplication is DB-backed via meta.alerted_at — survives restarts
    and works across multiple instances.
    """
    from open_webui.models.calendar import CalendarEvents
    from open_webui.socket.main import sio

    now_ns = int(time.time_ns())
    # Grace window covers one poll cycle + jitter so "At time of event"
    # alerts (alert_minutes=0) are not missed.
    grace_ns = (SCHEDULER_POLL_INTERVAL + 5) * 1_000_000_000

    async with get_async_db() as db:
        upcoming = await CalendarEvents.get_upcoming_events(now_ns, grace_ns=grace_ns, db=db)

    if not upcoming:
        return

    request = await _build_request(app)
    for event, user_tz in upcoming:
        # Skip if already alerted for this start time
        if event.meta and event.meta.get('alerted_at') == event.start_at:
            continue

        # Compute minutes until event starts
        minutes_until = max(0, int((event.start_at - now_ns) / (60 * 1_000_000_000)))

        alert_data = {
            'event_id': event.id,
            'title': event.title,
            'description': event.description or '',
            'start_at': event.start_at,
            'minutes_until': minutes_until,
            'calendar_id': event.calendar_id,
            'location': event.location or '',
        }

        from open_webui.models.calendar import CalendarEvent
        from sqlalchemy import select

        async with get_async_db() as db:
            current = await db.scalar(select(CalendarEvent).where(CalendarEvent.id == event.id).with_for_update())
            if (
                not current
                or current.is_cancelled
                or current.start_at != event.start_at
                or (current.meta or {}).get('alerted_at') == event.start_at
            ):
                continue
            time_str = f'in {minutes_until} min' if minutes_until > 0 else 'now'
            from open_webui.utils.inbox import consume_event
            from open_webui.models.notifications import emit_changes

            alert_event = build_event(
                request,
                EVENTS.CALENDAR_ALERT_TRIGGERED,
                subject_id=event.id,
                subject_type='calendar.event',
                source='scheduler',
                message=event.title,
                event_id=f'calendar:{event.id}:{event.start_at}',
                data={
                    **alert_data,
                    'user_id': event.user_id,
                    'starts_in': time_str,
                    'start_at': event.start_at,
                    'message': f'{event.title}: starting {time_str}',
                },
            )
            current.meta = {**(current.meta or {}), 'alerted_at': event.start_at}
            current.alert_at = None
            current.updated_at = time.time_ns()
            recipients = await consume_event(alert_event, db=db)
            await db.commit()
            await emit_changes(recipients)
            await publish_event(request, alert_event)

        await sio.emit(
            'events',
            {
                'data': {
                    'type': 'calendar:alert',
                    'data': alert_data,
                },
            },
            room=f'user:{event.user_id}',
        )


async def _record_run(
    request: Request,
    automation_id: str,
    status: str,
    chat_id: str = None,
    error: str = None,
    actor=None,
    output: str = None,
    notify: bool = True,
):
    """Insert a run record into automation_run."""
    async with get_async_db() as db:
        await AutomationRuns.insert(
            automation_id,
            status,
            chat_id=chat_id,
            error=error,
            output=output,
            notify=notify,
            request=request,
            event_actor=actor,
            db=db,
        )
