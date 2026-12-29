from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse, quote

import aiohttp
from sqlalchemy import select, update

from open_webui.env import ENABLE_EXPO_PUSH, EXPO_ACCESS_TOKEN
from open_webui.events import EVENT_DEFINITIONS_BY_NAME, LEGACY_EVENT_NAMES, NOTIFICATION_EVENTS
from open_webui.internal.db import get_async_db
from open_webui.models.auth_sessions import AuthSession
from open_webui.models.config import Config
from open_webui.models.users import UserModel, Users
from open_webui.retrieval.web.utils import validate_url
from open_webui.utils.auth import get_verified_user_by_id
from open_webui.utils.webhook import post_webhook


CHAT_FINISHED_EVENT = 'chat.response_completed'
CHAT_FAILED_EVENT = 'chat.response_failed'
CHAT_APPROVAL_EVENT = 'chat.approval_requested'
CHANNEL_MESSAGE_EVENT = 'channel.message_posted'
CALENDAR_ALERT_EVENT = 'calendar.alert_triggered'

VALID_EVENTS = set(NOTIFICATION_EVENTS)
LEGACY_EVENTS = {CHAT_FINISHED_EVENT, CHAT_FAILED_EVENT}
# Migrating an old webhook must not subscribe it to approval requests.
MIGRATED_EVENTS = VALID_EVENTS - {CHAT_APPROVAL_EVENT}
VALID_DELIVERY = {'away', 'always'}

DEFAULT_TARGET_ID = 'webhook'
DESCRIPTION_DEFAULT = object()
log = logging.getLogger(__name__)


async def _normalize_target(target: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    existing = existing or {}
    now = int(time.time())

    target_type = str(target.get('type') or existing.get('type') or 'webhook').strip()
    if target_type != 'webhook':
        raise ValueError('Unsupported notification target type')

    config = dict(existing.get('config') or {})
    config.update(target.get('config') or {})
    url = str(config.get('url') or '').strip()
    if not url:
        raise ValueError('Webhook URL is required')
    if '...' in url:
        url = str((existing.get('config') or {}).get('url') or '').strip()
    await asyncio.to_thread(validate_url, url)
    config['url'] = url

    target_id = str(target.get('id') or existing.get('id') or '').strip()
    if not target_id:
        target_id = urlparse(url).hostname or 'webhook'
    target_id = re.sub(r'[^a-zA-Z0-9_-]+', '-', target_id).strip('-').lower() or 'target'

    events = target['events'] if 'events' in target else existing.get('events', [])
    if events is None:
        events = []
    if not isinstance(events, list):
        raise ValueError('events must be a list')
    cleaned_events = []
    for event in events:
        event = LEGACY_EVENT_NAMES.get(str(event), str(event))
        if event not in VALID_EVENTS:
            raise ValueError(f'unsupported notification event: {event}')
        if event not in cleaned_events:
            cleaned_events.append(event)

    delivery = str(target.get('delivery') or existing.get('delivery') or 'away').strip()
    if delivery not in VALID_DELIVERY:
        raise ValueError('Invalid notification delivery mode')

    return {
        'id': target_id,
        'type': target_type,
        'enabled': bool(target.get('enabled', existing.get('enabled', True))),
        'events': cleaned_events,
        'delivery': delivery,
        'config': config,
        'created_at': int(existing.get('created_at') or now),
        'updated_at': now,
    }


def _public_target(target: dict[str, Any], default_target_id: str | None = None) -> dict[str, Any]:
    config = dict(target.get('config') or {})
    url = str(config.pop('url', '') or '')
    if url:
        parsed = urlparse(url)
        if parsed.hostname:
            path = parsed.path or ''
            suffix = path[-4:] if len(path) > 4 else path
            config['url_masked'] = f'{parsed.scheme}://{parsed.hostname}/...{suffix}'
        else:
            config['url_masked'] = '****'
    else:
        config['url_masked'] = ''
    return {**target, 'config': config, 'is_default': target.get('id') == default_target_id}


async def _notifications_for_user(user: UserModel) -> dict[str, Any]:
    settings = getattr(user, 'settings', None)
    settings = settings.model_dump(exclude_none=True) if hasattr(settings, 'model_dump') else dict(settings or {})
    notifications = dict(settings.get('notifications') or {})
    targets = notifications.get('targets')

    legacy_url = str(
        notifications.get('webhook_url') or settings.get('ui', {}).get('notifications', {}).get('webhook_url') or ''
    ).strip()

    if not isinstance(targets, list) or not targets:
        if legacy_url and not notifications.get('legacy_notification_events_migrated'):
            target = await _normalize_target(
                {
                    'id': DEFAULT_TARGET_ID,
                    'type': 'webhook',
                    'enabled': True,
                    'events': sorted(MIGRATED_EVENTS),
                    'delivery': 'away',
                    'config': {'url': legacy_url},
                }
            )
            notifications = {
                **notifications,
                'targets': [target],
                'default_target_id': DEFAULT_TARGET_ID,
                'legacy_notification_events_migrated': True,
            }
            await Users.update_user_settings_by_id(user.id, {'notifications': notifications})
    else:
        notifications['targets'] = [target for target in targets if isinstance(target, dict)]
        if not notifications.get('default_target_id'):
            notifications['default_target_id'] = (
                notifications['targets'][0].get('id') if notifications['targets'] else None
            )
        if legacy_url and not notifications.get('legacy_notification_events_migrated'):
            changed = False
            for target in notifications['targets']:
                if (
                    target.get('id') == DEFAULT_TARGET_ID
                    and str((target.get('config') or {}).get('url') or '').strip() == legacy_url
                    and set(target.get('events') or []) == LEGACY_EVENTS
                ):
                    target['events'] = sorted(MIGRATED_EVENTS)
                    changed = True
            notifications['legacy_notification_events_migrated'] = True
            if changed:
                await Users.update_user_settings_by_id(user.id, {'notifications': notifications})

    return notifications


async def _load_notifications(user_id: str) -> dict[str, Any]:
    user = await get_verified_user_by_id(user_id)
    if not user:
        raise ValueError('User not found')
    return await _notifications_for_user(user)


async def list_targets(user_id: str) -> dict[str, Any]:
    notifications = await _load_notifications(user_id)
    default_target_id = notifications.get('default_target_id')
    return {
        'targets': [_public_target(target, default_target_id) for target in notifications.get('targets') or []],
    }


async def create_target(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    notifications = await _load_notifications(user_id)
    targets = notifications.get('targets') or []
    has_explicit_id = bool(str(payload.get('id') or '').strip())
    target = await _normalize_target(payload)
    if any(str(existing.get('id', '')).lower() == target['id'].lower() for existing in targets):
        if has_explicit_id:
            raise ValueError('notification target id already exists')
        base = target['id']
        suffix = 2
        while any(str(existing.get('id', '')).lower() == target['id'].lower() for existing in targets):
            target['id'] = f'{base}-{suffix}'
            suffix += 1
    targets.append(target)
    notifications['targets'] = targets
    if not notifications.get('default_target_id'):
        notifications['default_target_id'] = target['id']
    await Users.update_user_settings_by_id(user_id, {'notifications': notifications})
    return _public_target(target, notifications.get('default_target_id'))


async def update_target(user_id: str, target_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    notifications = await _load_notifications(user_id)
    targets = notifications.get('targets') or []
    for index, existing in enumerate(targets):
        if str(existing.get('id', '')).lower() == target_id.lower():
            updated = await _normalize_target({'id': target_id, **payload}, existing=existing)
            if any(
                idx != index and str(target.get('id', '')).lower() == updated['id'].lower()
                for idx, target in enumerate(targets)
            ):
                raise ValueError('notification target id already exists')
            targets[index] = updated
            notifications['targets'] = targets
            if str(notifications.get('default_target_id') or '').lower() == target_id.lower():
                notifications['default_target_id'] = updated['id']
            await Users.update_user_settings_by_id(user_id, {'notifications': notifications})
            return _public_target(updated, notifications.get('default_target_id'))
    raise ValueError('Notification target not found')


async def delete_target(user_id: str, target_id: str) -> bool:
    notifications = await _load_notifications(user_id)
    targets = notifications.get('targets') or []
    next_targets = [target for target in targets if str(target.get('id', '')).lower() != target_id.lower()]
    if len(next_targets) == len(targets):
        return False
    notifications['targets'] = next_targets
    if str(notifications.get('default_target_id') or '').lower() == target_id.lower():
        notifications['default_target_id'] = next_targets[0].get('id') if next_targets else None
    await Users.update_user_settings_by_id(user_id, {'notifications': notifications})
    return True


async def set_default_target(user_id: str, target_id: str) -> dict[str, Any]:
    notifications = await _load_notifications(user_id)
    for target in notifications.get('targets') or []:
        if str(target.get('id', '')).lower() == target_id.lower():
            notifications['default_target_id'] = target['id']
            await Users.update_user_settings_by_id(user_id, {'notifications': notifications})
            return _public_target(target, target['id'])
    raise ValueError('Notification target not found')


def get_notification_event_catalog() -> list[dict[str, str]]:
    return [
        {
            'event': event_name,
            'label': EVENT_DEFINITIONS_BY_NAME[event_name].message or event_name,
            'description': EVENT_DEFINITIONS_BY_NAME[event_name].description or '',
        }
        for event_name in NOTIFICATION_EVENTS
    ]


def _find_target(notifications: dict[str, Any], target: str = '') -> dict[str, Any] | None:
    targets = notifications.get('targets') or []
    target = target.strip()
    target_id = target or str(notifications.get('default_target_id') or '')
    if not target_id:
        return None
    for item in targets:
        if str(item.get('id', '')).lower() == target_id.lower():
            return item
    return None


async def _send_webhook(
    app_name: str,
    target: dict[str, Any],
    message: str,
    data: dict[str, Any],
    title: str = '',
    description: str | None | object = DESCRIPTION_DEFAULT,
):
    url = str((target.get('config') or {}).get('url') or '').strip()
    if not url:
        raise ValueError('Webhook URL is required')
    if description is DESCRIPTION_DEFAULT:
        description = message if title else None
    ok = await post_webhook(app_name, url, title or message, data, description=description)
    if not ok:
        raise ValueError('Webhook delivery failed')


def _notification_webhook_content(event: Any) -> tuple[str, str, dict[str, Any], str | None]:
    data = event.data or {}

    if event.event in {CHAT_FINISHED_EVENT, CHAT_APPROVAL_EVENT}:
        title = str(data.get('title') or event.message or 'Chat finished')
        content = str(data.get('message') or '')
        url = str(data.get('url') or '')
        body = '\n'.join(part for part in (content, url) if part)
        return (
            f'**{title}**',
            body,
            {
                'action': 'chat_approval' if event.event == CHAT_APPROVAL_EVENT else 'chat',
                'message': content,
                'title': title,
                'url': url,
            },
            body,
        )

    if event.event == CHAT_FAILED_EVENT:
        title = str(event.message or 'Chat failed')
        content = str(data.get('message') or '')
        url = str(data.get('url') or '')
        body = '\n'.join(part for part in (content, url) if part)
        return (
            f'**{title}**',
            body,
            {
                'action': 'chat_failed',
                'message': content,
                'title': title,
                'url': url,
            },
            body,
        )

    if event.event == CHANNEL_MESSAGE_EVENT:
        channel_name = str(data.get('title') or event.message or 'Channel')
        content = str(data.get('content') or data.get('message') or '')
        url = str(data.get('url') or '')
        body = '\n'.join(part for part in (content, url) if part)
        return (
            f'**#{channel_name}**',
            body,
            {
                'action': 'channel',
                'message': content,
                'title': channel_name,
                'url': url,
            },
            body,
        )

    if event.event == CALENDAR_ALERT_EVENT:
        title = str(data.get('title') or event.message or 'Calendar alert')
        starts_in = str(data.get('starts_in') or '')
        message = f'**{title}**\nstarting {starts_in}'.strip()
        return (
            '',
            message,
            {
                'action': 'calendar_alert',
                'title': title,
                'minutes_until': data.get('minutes_until'),
                'event_id': data.get('event_id') or (event.subject or {}).get('id'),
            },
            None,
        )

    definition = EVENT_DEFINITIONS_BY_NAME.get(event.event)
    title = event.message or (definition.message if definition else event.event)
    message = str(data.get('message') or data.get('preview') or data.get('content_preview') or title)
    return str(title), message, event.model_dump(), message if title else None


# LICENSE covers this Open WebUI notification identifier.
# Do not alter, remove, obscure, or replace it except as LICENSE permits:
# https://docs.openwebui.com/license.
async def test_target(user_id: str, target_id: str, app_name: str = 'Open WebUI') -> dict[str, Any]:
    notifications = await _load_notifications(user_id)
    target = _find_target(notifications, target_id)
    if not target:
        raise ValueError('Notification target not found')
    await _send_webhook(
        app_name,
        target,
        # LICENSE covers this Open WebUI notification copy.
        # Do not alter, remove, obscure, or replace it except as LICENSE permits:
        # https://docs.openwebui.com/license.
        'This is a test notification from Open WebUI.',
        {'action': 'test', 'user_id': user_id},
        'Test notification',
    )
    return {'ok': True}


# LICENSE covers this Open WebUI notification identifier.
# Do not alter, remove, obscure, or replace it except as LICENSE permits:
# https://docs.openwebui.com/license.
async def notify_target(
    user_id: str,
    message: str,
    target: str = '',
    title: str = '',
    app_name: str = 'Open WebUI',
) -> dict[str, Any]:
    notifications = await _load_notifications(user_id)
    item = _find_target(notifications, target)
    if not item:
        raise ValueError('Notification target not found')
    if not item.get('enabled', True):
        raise ValueError('Notification target is disabled')
    await _send_webhook(
        app_name,
        item,
        message,
        {'action': 'notify', 'user_id': user_id, 'message': message, 'title': title},
        title or 'Notification',
    )
    return {'ok': True, 'target_id': item.get('id')}


async def send_approval_push(event: Any) -> None:
    data = event.data or {}
    user_id, chat_id = data.get('user_id'), data.get('chat_id')
    if not user_id or not chat_id or not await Config.get('notifications.enable'):
        return

    async with get_async_db() as db:
        devices = (
            await db.execute(
                select(AuthSession.expo_push_token, AuthSession.push_registration_id).where(
                    AuthSession.user_id == user_id,
                    AuthSession.refresh_token_id.is_not(None),
                    AuthSession.expires_at > int(time.time()),
                    AuthSession.expo_push_token.is_not(None),
                    AuthSession.push_registration_id.is_not(None),
                )
            )
        ).all()
    if not devices or not await get_verified_user_by_id(user_id):
        return

    # One project per Expo request. A server may have clients from different builds.
    headers = {'Authorization': f'Bearer {EXPO_ACCESS_TOKEN}'} if EXPO_ACCESS_TOKEN else {}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), headers=headers) as client:
        for token, registration_id in devices:
            # Only the routing identifiers and a fixed message may leave the server.
            payload = {
                'to': token,
                'title': 'Open WebUI',
                'body': 'Waiting for your answer' if data.get('question') else 'Waiting for approval',
                'channelId': 'approvals',
                'sound': 'default',
                'ttl': 300,
                'data': {'type': event.event, 'chatId': chat_id, 'registrationId': registration_id},
            }
            try:
                async with client.post(
                    'https://exp.host/--/api/v2/push/send', json=payload, allow_redirects=False
                ) as response:
                    if response.status != 200:
                        log.warning('Expo rejected approval notification (HTTP %s)', response.status)
                        continue
                    ticket = (await response.json()).get('data') or {}
                if isinstance(ticket, list):
                    ticket = ticket[0]
                if ticket.get('status') == 'ok':
                    continue
                if (ticket.get('details') or {}).get('error') == 'DeviceNotRegistered':
                    # A token may have rotated or moved to a new session during delivery.
                    async with get_async_db() as db:
                        await db.execute(
                            update(AuthSession)
                            .where(
                                AuthSession.expo_push_token == token,
                                AuthSession.push_registration_id == registration_id,
                            )
                            .values(expo_push_token=None, push_registration_id=None)
                        )
                        await db.commit()
                else:
                    log.warning('Expo did not accept approval notification')
            except Exception as exc:
                # Provider responses and database exceptions can contain push tokens.
                log.warning('Expo approval notification failed (%s)', type(exc).__name__)


async def dispatch_notification_event(app: Any, event: Any) -> None:
    if event.event not in VALID_EVENTS:
        return

    # Tether delivery is independent of webhooks and of whether a WebUI page is loaded.
    if event.event in {CHAT_FINISHED_EVENT, CHAT_FAILED_EVENT, CHAT_APPROVAL_EVENT, CALENDAR_ALERT_EVENT}:
        from open_webui.utils.tether import notify

        data = event.data or {}
        chat_id = data.get('chat_id') or (event.subject or {}).get('id')
        if event.event == CALENDAR_ALERT_EVENT or (chat_id and not str(chat_id).startswith('local:')):
            path = '/calendar' if event.event == CALENDAR_ALERT_EVENT else '/c/' + quote(str(chat_id), safe='')
            title = str(data.get('title') or event.message or 'Open WebUI')
            body = str(data.get('message') or '')
            body = re.sub(r'<details\b[^>]*>.*?</details>', '', body, flags=re.DOTALL | re.IGNORECASE)
            try:
                await notify(data.get('user_id'), event.id, f'{title} / Open WebUI', body, path)
            except Exception:
                log.exception('Tether notification delivery failed for event %s', event.id)

    if event.event == CHAT_APPROVAL_EVENT and ENABLE_EXPO_PUSH:
        try:
            await send_approval_push(event)
        except Exception as exc:
            log.warning('Mobile notification delivery failed (%s)', type(exc).__name__)

    if not await Config.get('ui.enable_user_webhooks'):
        return

    from open_webui.events import event_user_ids

    # LICENSE covers this Open WebUI notification identifier.
    # Do not alter, remove, obscure, or replace it except as LICENSE permits:
    # https://docs.openwebui.com/license.
    app_name = getattr(getattr(app, 'state', None), 'WEBUI_NAME', 'Open WebUI')
    for user_id in event_user_ids(event):
        try:
            user = await get_verified_user_by_id(user_id)
            if not user:
                continue
            notifications = await _notifications_for_user(user)
            is_active = False if event.event == CHANNEL_MESSAGE_EVENT else await Users.is_user_active(user_id)

            for target in notifications.get('targets') or []:
                if not target.get('enabled', True):
                    continue
                if event.event not in target.get('events', []):
                    continue
                if target.get('delivery', 'away') == 'away' and is_active:
                    continue

                title, message, data, description = _notification_webhook_content(event)
                await _send_webhook(app_name, target, message, data, title, description=description)
        except Exception:
            log.exception('Notification delivery failed for user %s and event %s', user_id, event.event)
