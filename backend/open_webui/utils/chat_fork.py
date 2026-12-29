from copy import deepcopy

from open_webui.models.chats import Chats
from open_webui.utils.machines import normalize_machine_id
from open_webui.utils.tool_approval import pending_tool_calls


def build_fork_history(messages_map: dict, source_message_id: str) -> tuple[dict, list[dict]]:
    if not messages_map:
        raise ValueError('chat has no messages to fork')

    branch: list[tuple[str, dict]] = []
    seen: set[str] = set()
    message_id = source_message_id

    while message_id:
        if message_id in seen:
            raise ValueError('message branch contains a cycle')
        seen.add(message_id)

        message = messages_map.get(message_id)
        if not isinstance(message, dict):
            raise ValueError('message not found')

        branch.append((message_id, message))
        message_id = message.get('parentId')

    fork_messages: dict[str, dict] = {}
    ordered_messages: list[dict] = []
    parent_id = None

    for message_id, message in reversed(branch):
        copied = deepcopy(message)
        copied['id'] = message_id
        copied['parentId'] = parent_id
        copied['childrenIds'] = []

        if parent_id:
            fork_messages[parent_id]['childrenIds'] = [message_id]

        fork_messages[message_id] = copied
        ordered_messages.append(copied)
        parent_id = message_id

    return {'messages': fork_messages, 'currentId': source_message_id}, ordered_messages


def close_pending_work(chat: dict, user_id: str, current_id: str | None = None) -> dict:
    """A copied chat without its machine and without anything that would still run in it."""
    saved_messages = Chats._history_messages(chat, user_id)
    if current_id not in saved_messages:
        current_id = Chats.get_current_message_id(chat)
    history = Chats.merge_history(None, {'messages': saved_messages, 'currentId': current_id})
    messages = history['messages']
    for message_id, message in list(messages.items()):
        if isinstance(message.get('output'), list):
            message['output'] = [item for item in message['output'] if isinstance(item, dict)]
            for call in pending_tool_calls(message['output']):
                call['status'] = 'rejected'
                call.pop('approved', None)
        if message.get('role') != 'user':
            message['done'] = True
        # Removing a message can leave its parent unanswered.
        while message_id in messages and not messages[message_id]['childrenIds']:
            message = messages[message_id]
            meta = message.get('meta') or {}
            if message.get('role') != 'user' or not (meta.get('internal') or meta.get('status') == 'pending'):
                break
            del messages[message_id]
            parent_id = message.get('parentId')
            if parent_id in messages:
                messages[parent_id]['childrenIds'].remove(message_id)
            if history['currentId'] == message_id:
                next_id = parent_id if parent_id in messages else next(reversed(messages), None)
                history['currentId'] = Chats._last_descendant_id(messages, next_id)
            message_id = parent_id
    copied_chat = {**chat, 'history': history, 'messages': list(messages.values())}
    return normalize_machine_id({**copied_chat, 'machine_id': None, 'working_directory': ''})
