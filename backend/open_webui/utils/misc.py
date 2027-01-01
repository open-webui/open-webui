from __future__ import annotations

import collections.abc
import difflib
import hashlib
import ipaddress
import logging
import math
import re
import threading
import time
import uuid
from collections import Counter
from datetime import timedelta
from email.message import Message
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional, Sequence, Union

import aiohttp
from fastapi import HTTPException
from open_webui.env import CHAT_STREAM_RESPONSE_CHUNK_MAX_BUFFER_SIZE
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.tool_calling import prepare_tool_call

log = logging.getLogger(__name__)
SURROGATE_RE = re.compile('[\ud800-\udfff]')
# Attachment references added by add_file_context, not typed by the user.
FILE_CONTEXT_RE = re.compile(r'^<attached_files>\n.*?\n</attached_files>\n\n', re.DOTALL)
CONTEXT_TAGS = {
    'memory_context': 'recall_memories',
    'available_skills': 'list_available_skills',
    'attached_knowledge': 'list_attached_knowledge',
}
CONTEXT_TAG_RE = re.compile(r'<(/?(?:attached_files|' + '|'.join(CONTEXT_TAGS) + r'))>', re.IGNORECASE)
MAX_DIFF_LINES = 5000
SKILL_TOOL_NAMES = frozenset(
    {'view_skill', 'read_skill_file', 'grep_skill_files', 'create_skill', 'update_skill_files'}
)
HIDDEN_TOOL_NAMES = SKILL_TOOL_NAMES | {'search_tools', 'call_tool'}


def append_user_context(message: dict, text: str) -> None:
    """Append an injected context block to a user message without breaking replay."""
    content = message.get('content')
    if isinstance(content, list):
        message['content'] = [*content, {'type': 'text', 'text': text}]
    elif isinstance(content, str) and content:
        message['content'] = f'{content}{text}' if FILE_CONTEXT_RE.fullmatch(content) else f'{content}\n\n{text}'
    else:
        message['content'] = text


def _split_trailing_context(text: str) -> tuple[str, list[str]]:
    """Peel injected trailing context blocks from user message text."""
    blocks: list[str] = []
    end = len(text)
    while True:
        for tag in CONTEXT_TAGS:
            close_tag = f'\n</{tag}>'
            if not text.endswith(close_tag, 0, end):
                continue
            open_tag = f'<{tag}>\n'
            inner_end = end - len(close_tag)
            last_close = text.rfind(close_tag, 0, inner_end)
            search_from = last_close + len(close_tag) if last_close != -1 else 0
            pos = text.rfind(f'\n\n{open_tag}', search_from, inner_end)
            if pos != -1:
                start = pos + 2
            elif search_from == 0 and text.startswith(open_tag, 0, inner_end):
                start = 0
            else:
                continue
            blocks.append(text[start:end])
            end = start - 2 if start > 0 else 0
            break
        else:
            break
    blocks.reverse()
    return text[:end], blocks


def deep_update(d, u):
    for k, v in u.items():
        if isinstance(v, collections.abc.Mapping):
            d[k] = deep_update(d.get(k, {}), v)
        else:
            d[k] = v
    return d


def merge_model_params(base: dict, override: dict) -> dict:
    params = {**base, **override}
    base_custom = base.get('custom_params')
    override_custom = override.get('custom_params')
    if isinstance(base_custom, dict) and (override_custom is None or isinstance(override_custom, dict)):
        params['custom_params'] = {**base_custom, **(override_custom or {})}
    return params


def get_response_error_detail(response: object) -> str:
    status_code = getattr(response, 'status_code', None)
    fallback = f'Provider returned HTTP {status_code}' if status_code else 'Provider returned an error'

    try:
        body = response.body
        if not isinstance(body, str):
            body = body.decode('utf-8', 'replace')
    except Exception:
        return fallback

    try:
        detail = JSONCodec.loads(body)
    except JSONCodec.JSONDecodeError:
        return body.strip() or fallback

    while isinstance(detail, dict):
        next_detail = None
        for key in ('error', 'message', 'detail'):
            if key in detail:
                next_detail = detail[key]
                break
        if next_detail is None:
            return str(detail)
        detail = next_detail

    return detail if isinstance(detail, str) else str(detail)


def _strip_filter_entry(entry):
    # Compose list-form env syntax passes surrounding quotes through verbatim
    return (entry or '').strip().strip('"\'').strip()


def get_allow_block_lists(filter_list):
    allow_list = []
    block_list = []

    for raw_entry in filter_list or []:
        entry = _strip_filter_entry(raw_entry)
        is_blocked = entry.startswith('!')
        if is_blocked:
            entry = _strip_filter_entry(entry[1:])
        if not entry:
            continue
        if is_blocked:
            block_list.append(entry)
        else:
            allow_list.append(entry)

    return allow_list, block_list


def is_string_allowed(string: Union[str, Sequence[str]], filter_list: list[str] | None = None) -> bool:
    """
    Checks if a string is allowed based on the provided filter list.
    :param string: The string or sequence of strings to check (e.g., domain or hostname).
    :param filter_list: List of allowed/blocked strings. Strings starting with "!" are blocked.
    :return: True if the string or sequence of strings is allowed, False otherwise.
    """
    if not filter_list:
        return True

    allow_list, block_list = get_allow_block_lists(filter_list)
    strings = [string] if isinstance(string, str) else list(string)

    # If allow list is non-empty, require domain to match one of them
    if allow_list:
        if not any(s.endswith(allowed) for s in strings for allowed in allow_list):
            return False

    # Block list always removes matches
    if any(s.endswith(blocked) for s in strings for blocked in block_list):
        return False

    return True


@lru_cache(maxsize=512)
def as_network(pattern: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network | None:
    """A filter entry read as an address range, or None when the entry names a host instead.

    Surrounding whitespace and a trailing dot are stripped here rather than by each caller,
    since ip_network rejects both and the callers do not normalise the same way.
    """
    try:
        return ipaddress.ip_network((pattern or '').strip().lower().rstrip('.'), strict=False)
    except ValueError:
        return None


def _host_matches_pattern(host: str, pattern: str) -> bool:
    """Match a hostname against a filter entry on DNS label boundaries.

    `pattern` matches `host` when equal or a parent domain of it, so `corp.com`
    matches `api.corp.com` but not `evilcorp.com`. Avoids the raw-suffix confusion
    of a plain endswith.

    An entry that names an address or a CIDR range is matched by containment instead, so
    `10.0.0.0/8` covers `10.1.2.3` and an address matches any spelling of itself in its own family.
    """
    host = (host or '').strip().lower().rstrip('.')
    pattern = (pattern or '').strip().lower().rstrip('.')
    if not host or not pattern:
        return False
    network = as_network(pattern)
    if network is not None:
        try:
            return ipaddress.ip_address(host) in network
        except ValueError:
            return False  # a hostname is never inside an address range
    return host == pattern or host.endswith('.' + pattern)


def is_host_allowed(host: Union[str, Sequence[str]], filter_list: list[str] | None = None) -> bool:
    """Allow/block a hostname (or list of hostnames / resolved IPs) against a
    WEB_FETCH_FILTER_LIST-style filter, matching on label boundaries.

    Pass a parsed hostname, never a full URL: matching against a URL lets a path
    component defeat the filter (e.g. ``https://blocked.example/x`` ends with ``/x``,
    not the blocked host). Entries prefixed with ``!`` are blocked; the rest form an allowlist.
    An entry naming an address or a CIDR range is matched by containment instead.
    """
    if not filter_list:
        return True

    allow_list, _ = get_allow_block_lists(filter_list)
    hosts = [host] if isinstance(host, str) else list(host or [])

    if allow_list:
        if not any(_host_matches_pattern(h, allowed) for h in hosts for allowed in allow_list):
            return False

    return not is_host_blocked(hosts, filter_list)


def is_host_blocked(host: Union[str, Sequence[str]], filter_list: list[str] | None = None) -> bool:
    """Whether a host or resolved address matches a block entry, ignoring any allow entries."""
    _, block_list = get_allow_block_lists(filter_list)
    hosts = [host] if isinstance(host, str) else list(host or [])
    return any(_host_matches_pattern(h, blocked) for h in hosts for blocked in block_list)


def is_empty_reply(message: dict) -> bool:
    """An assistant reply with nothing in it, such as a failed one. Requests leave these out."""
    return (
        message.get('role') == 'assistant'
        and not message.get('content')
        and all(
            isinstance(item, dict) and item.get('type') == 'open_webui:context' for item in message.get('output') or ()
        )
    )


def get_message_list(messages_map, message_id):
    """
    Reconstructs a list of messages in order up to the specified message_id.

    :param message_id: ID of the message to reconstruct the chain
    :param messages: Message history dict containing all messages
    :return: List of ordered messages starting from the root to the given message
    """

    # No history, no archaeology. An empty map gets an empty list.
    if not messages_map:
        return []  # Return empty list instead of None to prevent iteration errors

    # Find the message by its id
    current_message = messages_map.get(message_id)

    if not current_message:
        return []  # Return empty list instead of None to prevent iteration errors

    # Follow parentId back through the conversation family tree.
    message_list = []
    visited_message_ids = set()

    # Track the map keys, not the messages' own 'id' field: a message may omit it
    while current_message and message_id not in visited_message_ids:
        visited_message_ids.add(message_id)
        message_list.append(current_message)

        message_id = current_message.get('parentId')
        current_message = messages_map.get(message_id) if message_id else None

    message_list.reverse()
    return message_list


def get_messages_content(messages: list[dict]) -> str:
    return '\n'.join(
        [
            f'{role.upper()}: {get_content_from_message(message) or ""}'
            for message in messages
            if (role := message.get('role'))
        ]
    )


def get_last_user_message_item(messages: list[dict]) -> dict | None:
    for message in reversed(messages):
        if message.get('role') == 'user':
            return message
    return None


def is_user_text_part(item: object) -> bool:
    if not isinstance(item, dict) or item.get('type') != 'text':
        return False
    text = item.get('text') or ''
    if FILE_CONTEXT_RE.fullmatch(text):
        return False
    head, blocks = _split_trailing_context(text)
    return bool(head) or not blocks


def get_content_from_message(message: dict) -> str | None:
    content = message.get('content')
    if isinstance(content, list):
        is_user = message.get('role') == 'user'
        for item in content:
            if isinstance(item, dict) and item.get('type') == 'text' and (not is_user or is_user_text_part(item)):
                return item.get('text')
    elif content:
        if message.get('role') == 'user':
            return _split_trailing_context(FILE_CONTEXT_RE.sub('', content))[0]
        return content

    output_text = get_output_text(message.get('output'))
    return output_text or (content if isinstance(content, str) else None)


def get_output_text(output: list | None) -> str:
    if not isinstance(output, list):
        return ''

    texts = []
    for item in output:
        if not isinstance(item, dict) or item.get('type') != 'message':
            continue

        parts = item.get('content') or []
        if not isinstance(parts, list):
            continue

        text = ''.join(
            str(part.get('text')) for part in parts if isinstance(part, dict) and part.get('text') is not None
        )
        # isspace() avoids the full-string copy strip() would make
        if text and not text.isspace():
            texts.append(text)

    return '\n'.join(texts)


def is_hidden_tool_call(item: dict) -> bool:
    """Whether a tool call's arguments and result stay hidden in channels."""
    name = item.get('name')
    if item.get('hidden') or not isinstance(name, str) or not name:
        return True
    tool_id = item.get('tool_id')
    if (item.get('tool_type') or 'builtin') != 'builtin' or (
        isinstance(tool_id, str) and tool_id and not tool_id.startswith('builtin:')
    ):
        return False
    if name in HIDDEN_TOOL_NAMES:
        return True
    return name == 'run_program' and any(
        tool_name in str(item.get('arguments') or '') for tool_name in HIDDEN_TOOL_NAMES
    )


def strip_hidden_output(output: list) -> list:
    """Output items without hidden context, arguments and results."""
    hidden_call_ids: set[str] = set()
    stripped_output = []
    for item in output:
        item_type = item.get('type') if isinstance(item, dict) else None
        if item_type == 'open_webui:context':
            item = {**item, 'text': ''}
        elif item_type == 'open_webui:context_compaction':
            item = {**item, 'summary': ''}
        elif item_type == 'function_call':
            # A batch also holds the arguments of other, hidden calls.
            item = {
                key: value
                for key, value in item.items()
                if key not in ('original_arguments', 'provider_function', 'provider_batch', 'tool_targets')
            }
            if is_hidden_tool_call(item):
                for identifier in (item.get('call_id'), item.get('id')):
                    if isinstance(identifier, str) and identifier:
                        hidden_call_ids.add(identifier)
                item['arguments'] = '{}'
                item.pop('display_labels', None)
        elif item_type == 'function_call_output':
            call_id = item.get('call_id')
            if isinstance(call_id, str) and call_id in hidden_call_ids:
                item = {key: value for key, value in item.items() if key not in ('files', 'embeds')}
                item['output'] = []
        stripped_output.append(item)
    return stripped_output


def get_paired_tool_call_ids(messages: list[dict]) -> list[set[str]]:
    """Tool call ids answered within each message's assistant-plus-tool-results block."""
    paired_ids_by_message = [set() for _ in messages]
    for index, message in enumerate(messages):
        if message.get('role') != 'assistant' or not message.get('tool_calls'):
            continue

        block_end = index + 1
        while block_end < len(messages) and messages[block_end].get('role') == 'tool':
            block_end += 1

        requested_ids = {tool_call.get('id') for tool_call in message['tool_calls'] if tool_call.get('id')}
        completed_ids = {tool_message.get('tool_call_id') for tool_message in messages[index + 1 : block_end]}
        paired_ids = requested_ids & completed_ids
        for block_index in range(index, block_end):
            paired_ids_by_message[block_index] = paired_ids

    return paired_ids_by_message


def get_context_blocks(messages: list[dict], tag: str) -> list[str]:
    """All injected context blocks for tag in these messages, oldest first."""
    legacy_tool = CONTEXT_TAGS[tag]
    open_tag = f'<{tag}>\n'
    call_ids = {
        tool_call.get('id')
        for message in messages
        for tool_call in message.get('tool_calls') or []
        if (tool_call.get('function') or {}).get('name') == legacy_tool
    }
    blocks = []
    for message in messages:
        role = message.get('role')
        if role == 'tool' and message.get('tool_call_id') in call_ids:
            blocks.append(get_content_from_message(message) or '')
            continue
        if role != 'user':
            continue
        content = message.get('content')
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'text':
                    head, found = _split_trailing_context(item.get('text') or '')
                    if not head:
                        blocks.extend(block for block in found if block.startswith(open_tag))
        elif isinstance(content, str):
            _, found = _split_trailing_context(content)
            blocks.extend(block for block in found if block.startswith(open_tag))
    return blocks


def reconcile_tool_pairs(messages: list[dict]) -> list[dict]:
    """Drop unpaired tool_use / tool_result from a reconstructed conversation.

    Stored output can be incomplete — a tool result may be missing (e.g. the
    knowledge base was updated mid-chat, or the call was interrupted), or a
    tool call may be missing while its result survived.  Strict providers
    (Anthropic, AWS Bedrock Converse) reject either direction of mismatch.

    Well-formed output is unaffected: every id pairs, so nothing is stripped.
    """
    paired_ids_by_message = get_paired_tool_call_ids(messages)

    reconciled_messages = []
    for message, paired_ids in zip(messages, paired_ids_by_message):
        role = message.get('role')

        # Orphan tool result: not claimed by the assistant heading its tool block.
        if role == 'tool' and message.get('tool_call_id') not in paired_ids:
            continue

        # Non-assistant or no tool_calls — pass through unchanged.
        if role != 'assistant' or not message.get('tool_calls'):
            reconciled_messages.append(message)
            continue

        # Keep only tool_calls whose id received an adjacent tool-role response.
        valid_tool_calls = [tool_call for tool_call in message['tool_calls'] if tool_call.get('id') in paired_ids]

        if valid_tool_calls:
            reconciled_messages.append({**message, 'tool_calls': valid_tool_calls})
            continue

        # All tool_calls were orphans — keep the message only if it
        # carries meaningful text or reasoning content.
        content = get_content_from_message(message) or ''
        has_meaningful_content = content.strip() if isinstance(content, str) else content
        if has_meaningful_content or message.get('reasoning_content'):
            reconciled_messages.append({key: value for key, value in message.items() if key != 'tool_calls'})

    return reconciled_messages


def get_reasoning_details(payload: dict):
    if not isinstance(payload, dict):
        return None

    provider_fields = payload.get('provider_specific_fields') or {}
    provider_details = provider_fields.get('reasoning_details') if isinstance(provider_fields, dict) else None
    return payload.get('reasoning_details') or provider_details


def get_provider_function(item: dict) -> dict:
    """Restore the model's call when OWUI displays and executes a resolved target instead."""
    function = item.get('provider_function')
    if not isinstance(function, dict):
        function = item
    # Repair only the provider copy; failed calls and their original arguments remain intact.
    function = dict(function)
    if 'original_arguments' in function:
        function['arguments'] = function['original_arguments']
    original_arguments = function.get('arguments')
    if error := prepare_tool_call(function):
        function['arguments'] = JSONCodec.dumps({'error': error})
    else:
        try:
            # A valid JSON object goes back as the model wrote it, so its cached output still matches.
            if isinstance(JSONCodec.loads(original_arguments), dict):
                function['arguments'] = original_arguments
        except (TypeError, ValueError):
            pass
    return {
        'name': function.get('name', ''),
        'arguments': function['arguments'],
    }


def merge_tool_call_batches(output: list[dict]) -> list[dict]:
    """Replay each batch under its original provider ID with one ordered, combined result."""
    batches = {}
    results = {}
    for item in output:
        if item.get('type') == 'function_call' and item.get('provider_batch'):
            batches.setdefault(item['provider_batch']['call_id'], []).append(item)
        elif item.get('type') == 'function_call_output':
            results[item.get('call_id')] = item
    if not batches:
        return output

    members = {call['call_id']: batch_id for batch_id, calls in batches.items() for call in calls}
    replay = []
    emitted = set()
    remaining = {batch_id: {call['call_id'] for call in calls} for batch_id, calls in batches.items()}
    for item in output:
        batch_id = members.get(item.get('call_id'))
        if batch_id is None or item.get('type') not in {'function_call', 'function_call_output'}:
            replay.append(item)
            continue
        calls = batches[batch_id]
        batch = calls[0]['provider_batch']
        # Approval pauses can leave only part of a batch complete. Never replay an unpaired call.
        if len(calls) != batch['size'] or any(call['call_id'] not in results for call in calls):
            continue
        if item['type'] == 'function_call':
            if batch_id not in emitted:
                replay.append(
                    {
                        'type': 'function_call',
                        'id': calls[0].get('id', batch_id),
                        'call_id': batch_id,
                        **batch['function'],
                        'status': 'completed',
                    }
                )
                emitted.add(batch_id)
            continue
        remaining[batch_id].discard(item['call_id'])
        if remaining[batch_id]:
            continue
        entries, images = [], []
        for call in calls:
            result = results[call['call_id']]
            parts = result.get('output', [])
            entries.append(
                {
                    'tool_name': call['provider_batch']['tool_name'],
                    'status': result.get('status', call.get('status')),
                    'output': [part for part in parts if part.get('type') != 'input_image'],
                }
            )
            images.extend(part for part in parts if part.get('type') == 'input_image')
        replay.append(
            {
                'type': 'function_call_output',
                'call_id': batch_id,
                'output': [
                    {'type': 'input_text', 'text': JSONCodec.dumps({'results': entries}, ensure_ascii=False)},
                    *images,
                ],
                'status': 'completed',
            }
        )
    return replay


def convert_output_to_messages(
    output: list,
    raw: bool = False,
    reasoning_format: str | None = None,
    flatten_tool_images: bool = False,
) -> list[dict]:
    """
    Convert OR-aligned output items to OpenAI Chat Completion-format messages.

    This reconstructs the full conversation from the stored Responses API-native
    output items, including assistant messages with tool_calls arrays and tool
    role messages.

    Args:
        output: List of OR-aligned output items (Responses API format).
        raw: If True, include code interpreter blocks for LLM re-processing
             follow-ups.
        reasoning_format: How to include reasoning blocks in the output:
            - None: skip reasoning (default, safe for strict providers).
            - ``'thinking'``: set as ``thinking`` top-level field
              (for native Ollama).
            - ``'think_tags'``: wrap in ``<think>`` tags inside content
              (for legacy providers that expect reasoning as tagged content).
            - ``'reasoning_content'``: set as ``reasoning_content`` top-level field
              (for llama.cpp, which routes it via the chat template).
            - ``'reasoning'``: set as ``reasoning`` top-level field
              (for vLLM and OpenRouter).
        flatten_tool_images: Move tool output images into a following user
            message for Chat Completions providers.
    """
    if not output or not isinstance(output, list):
        return []

    output = merge_tool_call_batches(output)
    messages = []
    pending_tool_calls = []
    pending_content = []
    pending_reasoning = {}  # Reasoning fields for the next assistant message.
    pending_tool_image_urls = []
    pending_tool_outputs = []

    def flush_pending():
        nonlocal pending_content, pending_tool_calls, pending_reasoning
        if not pending_content and not pending_tool_calls and not pending_reasoning:
            return

        message = {
            'role': 'assistant',
            'content': '\n'.join(pending_content) if pending_content else (None if pending_tool_calls else ''),
            **({'tool_calls': pending_tool_calls} if pending_tool_calls else {}),
            **pending_reasoning,
        }

        if reasoning_format in pending_reasoning:
            message[reasoning_format] = '\n'.join(pending_reasoning[reasoning_format])
        elif pending_tool_calls and reasoning_format == 'reasoning_content':
            # DeepSeek rejects a tool call turn without reasoning_content.
            message['reasoning_content'] = ''

        messages.append(message)
        pending_content = []
        pending_tool_calls = []
        pending_reasoning = {}

    def flush_tool_images():
        nonlocal pending_tool_image_urls
        if not pending_tool_image_urls:
            return

        messages.append(
            {
                'role': 'user',
                'content': [
                    {
                        'type': 'text',
                        'text': 'Here are the images from the tool results above. Please analyze them.',
                    },
                    *[{'type': 'image_url', 'image_url': {'url': url}} for url in pending_tool_image_urls],
                ],
            }
        )
        pending_tool_image_urls = []

    def flush_tool_outputs():
        nonlocal pending_tool_outputs
        if not pending_tool_outputs:
            return

        pending_tool_outputs = [
            result
            for result in pending_tool_outputs
            if any(call['id'] == result.get('call_id') for call in pending_tool_calls)
        ]
        flush_pending()
        for output_item in pending_tool_outputs:
            output_parts = output_item.get('output', [])
            content = ''
            image_urls = []
            for part in output_parts:
                if part.get('type') == 'input_text':
                    output_text = part.get('text', '')
                    content += str(output_text) if not isinstance(output_text, str) else output_text
                elif part.get('type') == 'input_image':
                    url = part.get('image_url', '')
                    if url:
                        image_urls.append(url)

            if flatten_tool_images:
                messages.append(
                    {
                        'role': 'tool',
                        'tool_call_id': output_item.get('call_id', ''),
                        'content': content,
                    }
                )
                pending_tool_image_urls.extend(image_urls)
            elif image_urls:
                messages.append(
                    {
                        'role': 'tool',
                        'tool_call_id': output_item.get('call_id', ''),
                        'content': [
                            {'type': 'input_text', 'text': content},
                            *[{'type': 'input_image', 'image_url': url} for url in image_urls],
                        ],
                    }
                )
            else:
                messages.append(
                    {
                        'role': 'tool',
                        'tool_call_id': output_item.get('call_id', ''),
                        'content': content,
                    }
                )

        pending_tool_outputs = []

    for item in output:
        item_type = item.get('type', '')
        if item_type != 'function_call_output':
            flush_tool_outputs()
            flush_tool_images()

        if item_type == 'message':
            # Extract text from output_text content parts
            content_parts = item.get('content', [])
            text = ''
            for part in content_parts:
                if part.get('type') == 'output_text':
                    text += part.get('text', '')
            if text:
                pending_content.append(text)

        elif item_type == 'function_call':
            if not item.get('call_id') or item.get('status') not in {'completed', 'failed', 'rejected'}:
                continue

            # Collect tool calls to batch into assistant message
            pending_tool_calls.append(
                {
                    'id': item.get('call_id', ''),
                    'type': 'function',
                    'function': get_provider_function(item),
                }
            )

        elif item_type == 'function_call_output':
            pending_tool_outputs.append(item)

        elif item_type == 'reasoning':
            # Encrypted reasoning only helps the provider if it gets the item back whole.
            if raw and item.get('encrypted_content'):
                pending_reasoning.setdefault('reasoning_items', []).append(item)

            reasoning_details = item.get('reasoning_details') if raw else None
            if reasoning_details:
                reasoning_details = reasoning_details if isinstance(reasoning_details, list) else [reasoning_details]
                reasoning_details = [
                    detail
                    for detail in reasoning_details
                    if isinstance(detail, dict)
                    and (detail.get('format') != 'anthropic-claude-v1' or detail.get('signature'))
                ]
            if not reasoning_format and not reasoning_details:
                continue

            reasoning_text = ''
            source_list = item.get('summary', []) or item.get('content', [])
            for part in source_list:
                if part.get('type') == 'output_text':
                    reasoning_text += part.get('text', '')
                elif 'text' in part:
                    reasoning_text += part.get('text', '')

            if reasoning_text:
                if reasoning_format == 'think_tags':
                    # Legacy tag replay: embed in content with the item's original tags.
                    start_tag = item.get('start_tag', '<think>')
                    end_tag = item.get('end_tag', '</think>')
                    pending_content.append(f'{start_tag}{reasoning_text}{end_tag}')
                elif reasoning_format in {'thinking', 'reasoning_content', 'reasoning'}:
                    # Native providers: collect for their top-level reasoning field.
                    pending_reasoning.setdefault(reasoning_format, []).append(reasoning_text)

            if reasoning_details:
                pending_reasoning.setdefault('reasoning_details', []).extend(reasoning_details)

        elif item_type == 'open_webui:code_interpreter':
            # Always include code interpreter content so the LLM knows
            # the code was already executed and doesn't retry.
            code = item.get('code', '')
            code_output = item.get('output', '')

            if code:
                pending_content.append(f'<code_interpreter>\n{code}\n</code_interpreter>')

            if code_output:
                if isinstance(code_output, dict):
                    stdout = code_output.get('stdout', '')
                    result = code_output.get('result', '')
                    output_text = stdout or result
                else:
                    output_text = str(code_output)
                if output_text:
                    pending_content.append(f'<code_interpreter_output>\n{output_text}\n</code_interpreter_output>')

        elif item_type.startswith('open_webui:'):
            # Skip other extension types
            pass

    # Flush remaining content/tool_calls
    flush_tool_outputs()
    flush_tool_images()
    flush_pending()

    return reconcile_tool_pairs(messages)


def get_last_user_message(messages: list[dict]) -> str | None:
    message = get_last_user_message_item(messages)
    if message is None:
        return None
    return get_content_from_message(message)


def set_last_user_message_content(content: str, messages: list[dict]) -> list[dict]:
    """
    Replace the text content of the last user message in-place.
    Handles both plain-string and list-of-parts content formats.
    """
    for message in reversed(messages):
        if message.get('role') == 'user':
            if isinstance(message.get('content'), list):
                for item in message['content']:
                    if is_user_text_part(item):
                        item['text'] = content
                        break
            else:
                file_context_match = FILE_CONTEXT_RE.match(message.get('content') or '')
                message['content'] = (file_context_match.group(0) if file_context_match else '') + content
            break
    return messages


def get_last_assistant_message_item(messages: list[dict]) -> dict | None:
    for message in reversed(messages):
        if message['role'] == 'assistant':
            return message
    return None


def get_last_assistant_message(messages: list[dict]) -> str | None:
    for message in reversed(messages):
        if message['role'] == 'assistant':
            return get_content_from_message(message)
    return None


def get_system_message(messages: list[dict]) -> dict | None:
    for message in messages:
        if message.get('role') == 'system':
            return message
    return None


def get_system_prompt_from_message(message: dict) -> str:
    content = message.get('content')
    if isinstance(content, list):
        return '\n'.join(
            item['text']
            for item in content
            if isinstance(item, dict) and item.get('type') == 'text' and item.get('text')
        )
    return get_content_from_message(message) or ''


def remove_system_message(messages: list[dict]) -> list[dict]:
    return [message for message in messages if message['role'] != 'system']


def pop_system_message(messages: list[dict]) -> tuple[dict | None, list[dict]]:
    return get_system_message(messages), remove_system_message(messages)


def merge_system_messages(messages: list[dict]) -> list[dict]:
    """
    Merge all system messages into one at position 0.

    Some chat templates (e.g. Qwen) require exactly one system
    message at the start.  Multiple pipeline stages may each
    insert their own system message; this function consolidates
    them.
    """
    system_blocks: list[dict] = []
    other_messages: list[dict] = []

    for message in messages:
        if message.get('role') == 'system':
            start = len(system_blocks)
            content = message.get('content')
            if isinstance(content, list):
                system_blocks.extend(
                    item
                    for item in content
                    if isinstance(item, dict) and item.get('type') == 'text' and item.get('text')
                )
            elif content := get_content_from_message(message):
                system_blocks.append({'type': 'text', 'text': content})
            if (
                message.get('cache_control')
                and len(system_blocks) > start
                and not system_blocks[-1].get('cache_control')
            ):
                system_blocks[-1] = {**system_blocks[-1], 'cache_control': message['cache_control']}
        else:
            other_messages.append(message)

    if not system_blocks:
        return other_messages

    merged = {'role': 'system', 'content': system_blocks}
    # Prompt-cache markers only work on a content block, so keep the blocks when one is marked
    if not any(block.get('cache_control') for block in system_blocks):
        merged['content'] = get_system_prompt_from_message(merged)
    return [merged, *other_messages]


def update_message_content(message: dict, content: str, append: bool = True) -> dict:
    if isinstance(message['content'], list):
        # Shallow copies of the message share these blocks
        message['content'] = [dict(item) for item in message['content']]
        items = reversed(message['content']) if append else message['content']
        for item in items:
            if item['type'] == 'text':
                if append:
                    item['text'] = f'{item["text"]}\n{content}'
                else:
                    item['text'] = f'{content}\n{item["text"]}'
                break
    else:
        if append:
            message['content'] = f'{message["content"]}\n{content}'
        else:
            message['content'] = f'{content}\n{message["content"]}'
    return message


def replace_system_message_content(content: str, messages: list[dict]) -> dict:
    for message in messages:
        if message['role'] == 'system':
            message['content'] = content
            break
    return messages


def add_or_update_system_message(content: str, messages: list[dict], append: bool = False):
    """
    Adds a new system message at the beginning of the messages list
    or updates the existing system message at the beginning.

    :param msg: The message to be added or appended.
    :param messages: The list of message dictionaries.
    :return: The updated list of message dictionaries.
    """

    if messages and messages[0].get('role') == 'system':
        messages[0] = update_message_content(messages[0], content, append)
    else:
        # Insert at the beginning
        messages.insert(0, {'role': 'system', 'content': content})

    return messages


def add_or_update_user_message(content: str, messages: list[dict], append: bool = True):
    """
    Adds a new user message at the end of the messages list
    or updates the existing user message at the end.

    :param msg: The message to be added or appended.
    :param messages: The list of message dictionaries.
    :return: The updated list of message dictionaries.
    """

    if messages and messages[-1].get('role') == 'user':
        messages[-1] = update_message_content(messages[-1], content, append)
    else:
        # Insert at the end
        messages.append({'role': 'user', 'content': content})

    return messages


def prepend_to_first_user_message_content(content: str, messages: list[dict]) -> list[dict]:
    for message in messages:
        if message['role'] == 'user':
            message = update_message_content(message, content, append=False)
            break
    return messages


def append_or_update_assistant_message(content: str, messages: list[dict]):
    """
    Adds a new assistant message at the end of the messages list
    or updates the existing assistant message at the end.

    :param msg: The message to be added or appended.
    :param messages: The list of message dictionaries.
    :return: The updated list of message dictionaries.
    """

    if messages and messages[-1].get('role') == 'assistant':
        messages[-1]['content'] = f'{messages[-1]["content"]}\n{content}'
    else:
        # Insert at the end
        messages.append({'role': 'assistant', 'content': content})

    return messages


def strip_empty_content_blocks(messages: list[dict]) -> list[dict]:
    """
    Remove empty text content blocks from multimodal message content arrays.

    Providers like Gemini and Claude reject messages where a text block has
    an empty string.  This can happen when a user sends only file/image
    attachments without typing any text.
    """
    for message in messages:
        content = message.get('content')
        if isinstance(content, list):
            cleaned = [
                block
                for block in content
                if not (isinstance(block, dict) and block.get('type') == 'text' and not block.get('text', '').strip())
            ]
            if cleaned:
                message['content'] = cleaned
    return messages


def chat_completion_template(model: str, message_id: str | None = None):
    return {
        'id': message_id if message_id else f'{model}-{str(uuid.uuid4())}',
        'created': int(time.time()),
        'model': model,
        'choices': [{'index': 0, 'logprobs': None, 'finish_reason': None}],
    }


def chat_completion_chunk_template(
    model: str,
    content: str | None = None,
    reasoning_content: str | None = None,
    tool_calls: list[dict] | None = None,
    usage: dict | None = None,
    message_id: str | None = None,
) -> dict:
    template = chat_completion_template(model, message_id)
    template['object'] = 'chat.completion.chunk'

    template['choices'][0]['index'] = 0
    template['choices'][0]['delta'] = {}

    if content:
        template['choices'][0]['delta']['content'] = content

    if reasoning_content:
        template['choices'][0]['delta']['reasoning_content'] = reasoning_content

    if tool_calls:
        template['choices'][0]['delta']['tool_calls'] = tool_calls

    if not content and not reasoning_content and not tool_calls:
        template['choices'][0]['finish_reason'] = 'stop'

    if usage:
        template['usage'] = usage
    return template


def chat_completion_message_template(
    model: str,
    message: str | None = None,
    reasoning_content: str | None = None,
    tool_calls: list[dict] | None = None,
    usage: dict | None = None,
) -> dict:
    template = chat_completion_template(model)
    template['object'] = 'chat.completion'
    if message is not None:
        template['choices'][0]['message'] = {
            'role': 'assistant',
            'content': message,
            **({'reasoning_content': reasoning_content} if reasoning_content else {}),
            **({'tool_calls': tool_calls} if tool_calls else {}),
        }

    template['choices'][0]['finish_reason'] = 'tool_calls' if tool_calls else 'stop'

    if usage:
        template['usage'] = usage
    return template


def get_gravatar_url(email):
    # Trim and lowercase the email; the avatar should survive a stuck Shift key.
    address = str(email).strip().lower()

    # Hash the normalized email into its Gravatar calling card.
    hash_object = hashlib.sha256(address.encode())
    hash_hex = hash_object.hexdigest()

    # Send the hash to Gravatar; the email stays out of the URL.
    return f'https://www.gravatar.com/avatar/{hash_hex}?d=mp'


# Let what has been entrusted to us be kept whole,
# and let nothing be lost in the passing from hand to hand.
def calculate_sha256(file_path, chunk_size):
    # Read in chunks so large files do not need to fit in memory.
    sha256 = hashlib.sha256()
    with open(file_path, 'rb') as f:
        while chunk := f.read(chunk_size):
            sha256.update(chunk)
    return sha256.hexdigest()


def calculate_sha256_string(string):
    # Create a new SHA-256 hash object
    sha256_hash = hashlib.sha256()
    # Feed the hash UTF-8 bytes; it does not take strings on faith.
    sha256_hash.update(string.encode('utf-8'))
    # Return the hex fingerprint, now suitable for polite string comparison.
    hashed_string = sha256_hash.hexdigest()
    return hashed_string


def validate_email_format(email: str) -> bool:
    return bool(re.fullmatch(r'[^@\s]+@(?:[^@\s.]+(?:\.[^@\s.]+)+|localhost)', email, re.IGNORECASE))


def sanitize_filename(file_name):
    # Lowercase the filename; shouting does not help us find it.
    lower_case_file_name = file_name.lower()

    # Strip punctuation; word characters and whitespace make the guest list.
    sanitized_file_name = re.sub(r'[^\w\s]', '', lower_case_file_name)

    # Give each whitespace run one dash, regardless of its enthusiasm.
    final_file_name = re.sub(r'\s+', '-', sanitized_file_name)

    return final_file_name


def json_text_variants(value: str) -> list[str]:
    """Both spellings ``value`` can take inside a serialized JSON column, unquoted.

    Stored rows spell non-ASCII both ways — escaped to ``\\uXXXX`` or raw — so a LIKE
    against the stored text has to accept either. ASCII collapses to one.
    """
    raw = JSONCodec.dumps(value, ensure_ascii=False)[1:-1]
    escaped = JSONCodec.dumps(value, ensure_ascii=True)[1:-1]
    return [raw] if raw == escaped else [raw, escaped]


def limit_search_terms(terms: list) -> list:
    """The first 12 different terms."""
    return list(dict.fromkeys(terms))[:12]


def sanitize_text_for_db(text: str) -> str:
    """Remove null bytes and invalid UTF-8 surrogates from text for PostgreSQL storage."""
    if not isinstance(text, str):
        return text
    # Fast path: skip work when there are no null bytes or surrogate code points.
    if '\x00' not in text and not SURROGATE_RE.search(text):
        return text
    return SURROGATE_RE.sub('', text.replace('\x00', ''))


def _strip_null_bytes_deep(obj):
    """Inner recursive walk — only called when null bytes are known to be present."""
    if isinstance(obj, str):
        return sanitize_text_for_db(obj)
    elif isinstance(obj, dict):
        cleaned = {}
        for k, v in obj.items():
            cleaned[sanitize_text_for_db(k) if isinstance(k, str) else k] = _strip_null_bytes_deep(v)
        return cleaned
    elif isinstance(obj, list):
        return [_strip_null_bytes_deep(v) for v in obj]
    return obj


def _has_null_bytes_or_surrogates(obj) -> bool:
    """True if any string, key or value, has a null byte or surrogate."""
    if isinstance(obj, str):
        if '\x00' in obj:
            return True
        # O(1) in CPython, so ASCII strings such as base64 images skip the surrogate scan.
        if obj.isascii():
            return False
        try:
            obj.encode('utf-8')
            return False
        except UnicodeEncodeError:
            return True
    elif isinstance(obj, dict):
        return any(_has_null_bytes_or_surrogates(k) or _has_null_bytes_or_surrogates(v) for k, v in obj.items())
    elif isinstance(obj, list):
        return any(_has_null_bytes_or_surrogates(v) for v in obj)
    return False


def sanitize_data_for_db(obj):
    """Recursively sanitize all strings in a data structure for database storage.

    Performs a fast pre-check: scans every string once for
    null bytes or invalid UTF-8 surrogates. If none are found, the
    original object is returned immediately, skipping the expensive
    recursive walk.
    """
    if isinstance(obj, str):
        return sanitize_text_for_db(obj)
    if not _has_null_bytes_or_surrogates(obj):
        return obj
    return _strip_null_bytes_deep(obj)


def sanitize_metadata(metadata: dict) -> dict:
    """
    Return a JSON-safe copy of a metadata dict for database storage.

    The middleware metadata accumulates non-serializable Python objects
    (e.g. callable tool functions, MCP client instances) that cause
    PostgreSQL JSON inserts to fail.  This helper strips those out while
    preserving the primitive data needed for file-to-chat linking.
    """
    if not isinstance(metadata, dict):
        return metadata

    def _sanitize(obj):
        if isinstance(obj, (str, int, float, bool, type(None))):
            return obj
        if isinstance(obj, dict):
            return {k: _sanitize(v) for k, v in obj.items() if not callable(v) and _is_serializable(v)}
        if isinstance(obj, list):
            return [_sanitize(v) for v in obj if not callable(v) and _is_serializable(v)]
        if callable(obj):
            return None
        # Last resort: try to see if it's serializable
        try:
            JSONCodec.dumps(obj)
            return obj
        except (TypeError, ValueError):
            return None

    def _is_serializable(obj):
        """Quick check whether a value can survive JSON serialization."""
        if isinstance(obj, (str, int, float, bool, type(None), dict, list)):
            return True
        try:
            JSONCodec.dumps(obj)
            return True
        except (TypeError, ValueError):
            return False

    return _sanitize(metadata)


def extract_folders_after_data_docs(path):
    # Convert the path to a Path object if it's not already
    path = Path(path)

    # Extract parts of the path
    parts = path.parts

    # Find the index of '/data/docs' in the path
    try:
        index_data_docs = parts.index('data') + 1
        index_docs = parts.index('docs', index_data_docs) + 1
    except ValueError:
        return []

    # Collect the folder ancestry; the filename is not invited.
    tags = []

    folders = parts[index_docs:-1]
    for idx, _ in enumerate(folders):
        tags.append('/'.join(folders[: idx + 1]))

    return tags


def parse_duration(duration: str) -> timedelta | None:
    if duration == '-1' or duration == '0':
        return None

    # Regular expression to find number and unit pairs
    pattern = r'(-?\d+(\.\d+)?)(ms|s|m|h|d|w)'
    matches = re.findall(pattern, duration)

    if not matches:
        raise ValueError('Invalid duration string')

    total_duration = timedelta()

    for number, _, unit in matches:
        number = float(number)
        if unit == 'ms':
            total_duration += timedelta(milliseconds=number)
        elif unit == 's':
            total_duration += timedelta(seconds=number)
        elif unit == 'm':
            total_duration += timedelta(minutes=number)
        elif unit == 'h':
            total_duration += timedelta(hours=number)
        elif unit == 'd':
            total_duration += timedelta(days=number)
        elif unit == 'w':
            total_duration += timedelta(weeks=number)

    return total_duration


def parse_ollama_modelfile(model_text):
    parameters_meta = {
        'mirostat': int,
        'mirostat_eta': float,
        'mirostat_tau': float,
        'num_ctx': int,
        'repeat_last_n': int,
        'repeat_penalty': float,
        'temperature': float,
        'seed': int,
        'tfs_z': float,
        'num_predict': int,
        'top_k': int,
        'top_p': float,
        'num_keep': int,
        'presence_penalty': float,
        'frequency_penalty': float,
        'num_batch': int,
        'num_gpu': int,
        'use_mmap': bool,
        'use_mlock': bool,
        'num_thread': int,
    }

    data = {'base_model_id': None, 'params': {}}

    # Parse base model
    base_model_match = re.search(r'^FROM\s+(\w+)', model_text, re.MULTILINE | re.IGNORECASE)
    if base_model_match:
        data['base_model_id'] = base_model_match.group(1)

    # Parse template
    template_match = re.search(r'TEMPLATE\s+"""(.+?)"""', model_text, re.DOTALL | re.IGNORECASE)
    if template_match:
        data['params'] = {'template': template_match.group(1).strip()}

    # Parse stops
    stops = re.findall(r'PARAMETER stop "(.*?)"', model_text, re.IGNORECASE)
    if stops:
        data['params']['stop'] = stops

    # Parse other parameters from the provided list
    for param, param_type in parameters_meta.items():
        param_match = re.search(rf'PARAMETER {param} (.+)', model_text, re.IGNORECASE)
        if param_match:
            value = param_match.group(1)

            try:
                if param_type is int:
                    value = int(value)
                elif param_type is float:
                    value = float(value)
                elif param_type is bool:
                    value = value.lower() == 'true'
            except Exception as e:
                log.exception(f'Failed to parse parameter {param}: {e}')
                continue

            data['params'][param] = value

    # Parse adapter
    adapter_match = re.search(r'ADAPTER (.+)', model_text, re.IGNORECASE)
    if adapter_match:
        data['params']['adapter'] = adapter_match.group(1)

    # Parse system description
    system_desc_match = re.search(r'SYSTEM\s+"""(.+?)"""', model_text, re.DOTALL | re.IGNORECASE)
    system_desc_match_single = re.search(r'SYSTEM\s+([^\n]+)', model_text, re.IGNORECASE)

    if system_desc_match:
        data['params']['system'] = system_desc_match.group(1).strip()
    elif system_desc_match_single:
        data['params']['system'] = system_desc_match_single.group(1).strip()

    # Parse messages
    messages = []
    message_matches = re.findall(r'MESSAGE (\w+) (.+)', model_text, re.IGNORECASE)
    for role, content in message_matches:
        messages.append({'role': role, 'content': content})

    if messages:
        data['params']['messages'] = messages

    return data


def convert_logit_bias_input_to_json(logit_bias_input) -> str | None:
    if not logit_bias_input:
        return None

    if isinstance(logit_bias_input, dict):
        return JSONCodec.dumps(logit_bias_input)

    logit_bias_pairs = logit_bias_input.split(',')
    logit_bias_json = {}
    for pair in logit_bias_pairs:
        token, bias = pair.split(':')
        token = str(token.strip())
        bias = int(bias.strip())
        bias = 100 if bias > 100 else -100 if bias < -100 else bias
        logit_bias_json[token] = bias
    return JSONCodec.dumps(logit_bias_json)


def freeze(value):
    """
    Freeze a value to make it hashable.
    """
    if isinstance(value, dict):
        return frozenset((k, freeze(v)) for k, v in value.items())
    elif isinstance(value, list):
        return tuple(freeze(v) for v in value)
    return value


def throttle(interval: float = 10.0):
    """
    Decorator to prevent a function from being called more than once within a specified duration.
    If the function is called again within the duration, it returns None. To avoid returning
    different types, the return type of the function should be T | None.

    :param interval: Duration in seconds to wait before allowing the function to be called again.
                     Zero or negative disables throttling.
    """

    def decorator(func):
        if interval <= 0:
            return func

        last_calls = {}
        lock = threading.Lock()

        async def wrapper(*args, **kwargs):
            key = (args, freeze(kwargs))
            now = time.time()
            if now - last_calls.get(key, 0) < interval:
                return None
            with lock:
                if now - last_calls.get(key, 0) < interval:
                    return None
                last_calls[key] = now
            return await func(*args, **kwargs)

        return wrapper

    return decorator


def _parse_mime_type(mime_type: str) -> tuple[str, str, dict] | None:
    message = Message()
    message['content-type'] = mime_type
    (full_type, _), *params = message.get_params() or [('', '')]
    main_type, _, subtype = full_type.lower().partition('/')
    if not main_type or not subtype or '/' in subtype:
        return None
    return main_type, subtype, dict(params)


def strict_match_mime_type(supported: list[str] | str, header: str | None) -> str | None:
    """
    Strictly match the mime type with the supported mime types.

    A supported type matches when its type and subtype equal the header's or are '*',
    and the header carries every parameter it names.

    :param supported: The supported mime types.
    :param header: The header to match.
    :return: The matched mime type or None if no match is found.
    """

    try:
        if isinstance(supported, str):
            supported = supported.split(',')

        supported = [s.strip() for s in supported if s.strip() and '/' in s]

        if len(supported) == 0:
            # Default to common types if none are specified
            supported = ['audio/*', 'video/webm']

        parsed_header = _parse_mime_type(header or '')
        if not parsed_header or '*' in parsed_header[:2]:
            return None
        header_type, header_subtype, header_params = parsed_header

        for candidate in supported:
            parsed_candidate = _parse_mime_type(candidate)
            if not parsed_candidate:
                continue
            candidate_type, candidate_subtype, candidate_params = parsed_candidate
            if (
                candidate_type in (header_type, '*')
                and candidate_subtype in (header_subtype, '*')
                and candidate_params.items() <= header_params.items()
            ):
                return candidate
        return None
    except Exception as e:
        log.exception(f'Failed to match mime type {header}: {e}')
        return None


def is_raster_image_content_type(content_type: str | None) -> bool:
    """Return True if the content type is an image that decodes as a bitmap; SVG is XML."""
    base_content_type = (content_type or '').split(';')[0].strip().lower()
    return base_content_type.startswith('image/') and base_content_type != 'image/svg+xml'


def get_media_capability(content_type: str | None) -> str | None:
    """Return the model capability that lets a file of this type be sent as is."""
    base_content_type = (content_type or '').split(';')[0].strip().lower()
    if base_content_type.startswith('audio/'):
        return 'audio_input'
    # Not every video type: .ts source files can arrive as video/mp2t.
    if base_content_type in ('video/mp4', 'video/mpeg', 'video/quicktime', 'video/webm'):
        return 'video_input'
    return None


def extract_urls(text: str) -> list[str]:
    # Regex pattern to match URLs
    url_pattern = re.compile(r'(https?://[^\s]+)', re.IGNORECASE)  # Matches http and https URLs
    return url_pattern.findall(text)


# Let what falters have another chance,
# and let the third try be kinder than the first two.
async def cleanup_response(
    response: aiohttp.ClientResponse | None,
    session: aiohttp.ClientSession | None,
):
    if response:
        if not response.closed:
            # Close directly, and await completion if the implementation returns an awaitable.
            result = response.close()
            if result is not None:
                await result
    if session:
        if not session.closed:
            result = session.close()
            if result is not None:
                await result


async def stream_wrapper(response, session, content_handler=None):
    """
    Wrap a stream to ensure cleanup happens even if streaming is interrupted.
    This is more reliable than BackgroundTask which may not run if client disconnects.
    """
    try:
        stream = content_handler(response.content) if content_handler else response.content
        async for chunk in stream:
            yield chunk
    finally:
        await cleanup_response(response, session)


def stream_chunks_handler(stream: aiohttp.StreamReader):
    """
    Assemble lines from raw chunks, so a line over aiohttp's reader limit no longer aborts the stream.
    When CHAT_STREAM_RESPONSE_CHUNK_MAX_BUFFER_SIZE is positive, a line exceeding it is dropped.

    :param stream: The stream reader to handle.
    :return: An async generator that yields the stream one line at a time.
    """

    max_buffer_size = CHAT_STREAM_RESPONSE_CHUNK_MAX_BUFFER_SIZE
    if max_buffer_size is None or max_buffer_size <= 0:
        max_buffer_size = float('inf')  # non-positive: no line is too long

    async def yield_safe_stream_chunks():
        buffer = bytearray()  # bytearray, not bytes: `+=` on bytes reallocates, quadratic on long lines
        dropping_line_tail = False

        async for data, _ in stream.iter_chunks():
            if dropping_line_tail:
                newline_idx = data.find(b'\n')
                if newline_idx == -1:
                    continue
                dropping_line_tail = False
                data = data[newline_idx + 1 :]

            if not data:
                continue

            buffer += data

            # Only split once a line completed: splitting every chunk re-copies the buffer, quadratic
            if b'\n' in data:
                *lines, rest = bytes(buffer).split(b'\n')
                buffer = bytearray(rest)

                for line in lines:
                    if len(line) > max_buffer_size:
                        log.info('Dropped line over max buffer size: %s bytes', len(line))
                    else:
                        yield line + b'\n'

            # Oversized line still arriving: drop it instead of buffering the rest
            if len(buffer) > max_buffer_size:
                log.info('Dropping line over max buffer size, buffered so far: %s bytes', len(buffer))
                dropping_line_tail = True
                buffer.clear()

        if buffer:
            yield bytes(buffer)

    return yield_safe_stream_chunks()


def unified_text_diff(old: str, new: str, fromfile: str, tofile: str) -> list[str]:
    # splitlines handles a missing final newline and CRLF without breaking the renderer.
    old_lines, new_lines = old.splitlines(), new.splitlines()
    if max(len(old_lines), len(new_lines)) > MAX_DIFF_LINES:
        raise HTTPException(status_code=413, detail=f'Diff is limited to {MAX_DIFF_LINES} lines per version')
    return list(difflib.unified_diff(old_lines, new_lines, fromfile=fromfile, tofile=tofile, lineterm=''))


def bm25_scores(corpus: Sequence[Sequence[str]], query: Sequence[str]) -> list[float]:
    """Score tokenized documents against a tokenized query with Okapi BM25."""
    k1 = 1.5
    b = 0.75
    epsilon = 0.25

    doc_lengths = [len(document) for document in corpus]
    total_length = sum(doc_lengths)
    if not total_length or not query:
        return [0.0] * len(corpus)

    corpus_size = len(corpus)
    avg_doc_length = total_length / corpus_size
    doc_term_counts = [Counter(document) for document in corpus]
    term_doc_counts = Counter(term for counts in doc_term_counts for term in counts)
    raw_idf = {
        term: math.log(corpus_size - doc_count + 0.5) - math.log(doc_count + 0.5)
        for term, doc_count in term_doc_counts.items()
    }
    floor_idf = epsilon * (sum(raw_idf.values()) / len(raw_idf))

    length_norms = [k1 * (1 - b + b * length / avg_doc_length) for length in doc_lengths]
    scores = [0.0] * corpus_size
    for term, weight in Counter(query).items():
        idf = raw_idf.get(term)
        if not idf:
            continue
        if idf < 0:
            idf = floor_idf
        for index, counts in enumerate(doc_term_counts):
            freq = counts.get(term, 0)
            if freq:
                scores[index] += weight * idf * (freq * (k1 + 1) / (freq + length_norms[index]))
    return scores
