"""Persist native agent output and approvals using WebUI chat messages."""

import asyncio
import copy
import json
import time
from uuid import uuid4

from open_webui.models.chats import Chats
from open_webui.socket.main import get_event_emitter
from open_webui.runs import append_response_stream, clear_response_stream, save_response_stream
from open_webui.utils.auth import create_token
from open_webui.utils.misc import sanitize_data_for_db
from open_webui.utils.redis import get_redis_client
from open_webui.utils.tool_approval import publish_tool_approval_event
from open_webui.utils.tool_permissions import requires_tool_approval
from redis.asyncio import Redis


class Output:
    """Use WebUI's persisted output cards; each item keeps the provider's own event in provider_data."""

    def __init__(self, request, metadata, user, check_connection, form_data):
        self.request = request
        self.metadata, self.user = metadata, user
        self.form_data = form_data
        self.check_connection = check_connection
        self.items = []
        self.state = {}
        self.content = ''
        self.usage = None
        self.emitter = None
        self.last_flush = 0
        # What the page was last sent, and the stream event number, so only changes go out.
        self.sent = []
        self.sequence = 0
        # Byte sizes of the live copy in Redis and of its last full write; zero means rewrite it.
        self.stream_size = 0
        self.snapshot_size = 0
        self.redis: Redis | None = get_redis_client(async_mode=True)
        self.lock = asyncio.Lock()
        # Set by agents that take messages while they work.
        self.steer = None

    async def flush(self, done=False, force=False, persist=False):
        if not force and not done and time.monotonic() - self.last_flush < 0.05:
            return
        if self.emitter is None:
            self.emitter = await get_event_emitter(self.metadata, update_db=False)
        self.last_flush = time.monotonic()
        events = None if persist or done else self.changes()
        if events is not None:
            if not events:
                return
            for event in events:
                self.sequence += 1
                event['sequence'] = self.sequence
            await self.save_stream(events)
            for event in events:
                await self.emitter({'type': 'response:completion', 'data': event})
            return
        if not done:
            self.sequence += 1
        if persist or done:
            # Approval cards must exist in the DB before users can answer them.
            await self.save(done=done)
            await clear_response_stream(self.redis, self.metadata.get('run_id'))
            self.stream_size = 0
        else:
            await self.save_stream()
        self.sent = copy.deepcopy(self.items)
        await self.emitter(
            {
                'type': 'chat:completion',
                'data': {
                    'content': self.content,
                    'output': list(self.sent),
                    'done': done,
                    'usage': self.usage,
                    **({} if done else {'sequence': self.sequence}),
                },
            }
        )

    def changes(self):
        """Record and return the stream events that bring the page up to date, or None if items moved."""
        if len(self.items) < len(self.sent) or any(
            item['id'] != sent['id'] for item, sent in zip(self.items, self.sent)
        ):
            return None
        events = []
        for index, item in enumerate(self.items):
            sent = self.sent[index] if index < len(self.sent) else None
            if item == sent:
                continue
            snapshot = copy.deepcopy(item)
            if sent is None:
                self.sent.append(snapshot)
            else:
                self.sent[index] = snapshot
            if item['type'] in {'message', 'reasoning'}:
                # Text only grows: open the item empty, then send what was added.
                part = item['content'][0]
                if sent is None:
                    sent = {**item, 'content': [{**part, 'text': ''}]}
                    events.append({'type': 'response.output_item.added', 'output_index': index, 'item': sent})
                text = sent['content'][0]['text']
                if part['text'].startswith(text) and {**sent, 'content': None} == {**item, 'content': None}:
                    if part['text'] != text:
                        events.append(
                            {
                                'type': f'response.{part["type"]}.delta',
                                'item_id': item['id'],
                                'output_index': index,
                                'content_index': 0,
                                'delta': part['text'][len(text) :],
                            }
                        )
                    continue
            events.append(
                {
                    'type': 'response.output_item.added' if sent is None else 'response.output_item.done',
                    'output_index': index,
                    'item': snapshot,
                }
            )
        return events

    async def save_stream(self, events=()):
        """Keep the copy a reloaded page reads in step with what was sent."""
        run_id = self.metadata.get('run_id')
        if events and self.stream_size:
            size = await append_response_stream(self.redis, run_id, events, self.stream_size)
            # Rewrite it once the appended events outgrow it, as chat streaming does.
            if size and (not self.redis or size <= max(self.snapshot_size * 2, 4096)):
                self.stream_size = size
                return
        self.stream_size = self.snapshot_size = await save_response_stream(
            self.redis,
            run_id,
            self.metadata['chat_id'],
            self.metadata['message_id'],
            sanitize_data_for_db(self.items),
            self.sequence,
        )

    async def save(self, done=False):
        async with self.lock:
            async with Chats.edit_message_output(self.metadata['chat_id'], self.metadata['message_id']) as message:
                if message is None:
                    raise ValueError('Agent chat message no longer exists')
                # Approval responses arrive through another request/worker. Never overwrite them.
                resolutions = {
                    i.get('call_id'): i.get('agent_resolution')
                    for i in message.get('output', [])
                    if i.get('agent_resolution')
                }
                for item in self.items:
                    if item.get('call_id') in resolutions:
                        item['agent_resolution'] = resolutions[item['call_id']]
                message.update(content=self.content, output=copy.deepcopy(self.items), done=done)
                if self.usage is not None:
                    message['usage'] = self.usage
                meta = dict(message.get('meta') or {})
                meta['model_name'] = f'{self.state["provider"]}/{self.state["model"]}'
                meta['agent'] = create_token(
                    {'typ': 'agent_session', 'user': self.user.id, 'chat': self.metadata['chat_id'], **self.state}
                )
                if done:
                    meta['response_ended_at'] = time.time()
                message['meta'] = meta

    def running_from(self):
        """Where the steps still running begin, with the approvals asked for them."""
        start = next(
            (
                index
                for index, item in enumerate(self.items)
                if item['type'] == 'function_call' and item.get('status') in {'pending', 'in_progress'}
            ),
            len(self.items),
        )
        while start and self.items[start - 1].get('call_id', '').startswith('approval_'):
            start -= 1
        return start

    def can_steer(self):
        """Whether the agent is not writing or waiting for an answer, and has done something to leave in this reply."""
        return (
            self.steer is not None
            and bool(self.items)
            and self.items[-1]['type'] in {'function_call', 'function_call_output'}
            and not any(item.get('status') == 'pending' for item in self.items)
            and any(item['type'] != 'reasoning' for item in self.items[: self.running_from()])
        )

    async def continue_in(self, user_message_id, message_id):
        """End this reply and go on in the next one, with the steps still running."""
        ended = copy.copy(self)
        ended.metadata = dict(self.metadata)
        # The agent's turn goes on, so it can't be resumed from here.
        ended.state = {key: value for key, value in self.state.items() if key != 'turn'}
        start = self.running_from()
        ended.items, self.items = self.items[:start], self.items[start:]
        for item in ended.items:
            if item.get('status') == 'in_progress':
                item['status'] = 'completed'
        for output in (ended, self):
            output.content = '\n\n'.join(
                item['content'][0]['text'] for item in output.items if item['type'] == 'message'
            )
        self.metadata.update(message_id=message_id, user_message_id=user_message_id)
        await ended.save(done=True)
        await clear_response_stream(self.redis, self.metadata.get('run_id'))
        await self.flush(force=True, persist=True)

    async def text(self, text, reasoning=False):
        kind = 'reasoning' if reasoning else 'message'
        if not self.items or self.items[-1]['type'] != kind:
            if not reasoning and self.content:
                self.content += '\n\n'
            self.items.append(
                {
                    'id': uuid4().hex,
                    'type': kind,
                    'role': 'assistant',
                    'status': 'in_progress',
                    'content': [{'type': 'reasoning_text' if reasoning else 'output_text', 'text': ''}],
                }
            )
        self.items[-1]['content'][0]['text'] += text
        if not reasoning:
            self.content += text
        await self.flush()

    async def tool(self, call_id, name, arguments, provider_data=None, result=None, done=False):
        item = next((i for i in self.items if i.get('call_id') == call_id and i['type'] == 'function_call'), None)
        started = item is None
        if started:
            item = {'type': 'function_call', 'id': call_id, 'call_id': call_id}
            self.items.append(item)
        item.update(
            name=name,
            arguments=json.dumps(arguments),
            status='completed' if done else 'in_progress',
            provider_data=provider_data,
        )
        if done:
            self.items[:] = [
                i for i in self.items if not (i['type'] == 'function_call_output' and i.get('call_id') == call_id)
            ]
            self.items.append(
                {
                    'type': 'function_call_output',
                    'id': f'out_{call_id}',
                    'call_id': call_id,
                    'output': [
                        {'type': 'input_text', 'text': result if isinstance(result, str) else json.dumps(result)}
                    ],
                    'status': 'completed',
                }
            )
        # Progress updates wait like text; a step's start and end show at once.
        await self.flush(force=started or done)

    async def approve(self, name, arguments, provider_data, timeout=None):
        call_id = f'approval_{uuid4().hex}'
        item = {
            'type': 'function_call',
            'id': call_id,
            'call_id': call_id,
            'name': name,
            'arguments': json.dumps(arguments),
            'status': 'pending',
            'provider_data': provider_data,
        }
        resolution = None
        # Questions need an answer even when tool execution has Full access.
        if name != 'ask_user' and not await requires_tool_approval(
            self.form_data,
            self.metadata,
            item,
            {
                'type': 'agent',
                'tool_id': f'agent:{self.state["provider"]}:{name}',
                'spec': {
                    'name': name,
                    'description': f'Native {self.state["provider"]} agent tool in {self.state["cwd"]}',
                },
            },
            arguments,
        ):
            resolution = {'action': 'approve'}
        self.items.append(item)
        pending = resolution is None
        if resolution is None:
            await self.flush(force=True, persist=True)
            await publish_tool_approval_event(self.request, self.user, self.metadata, question=name == 'ask_user')
        deadline = time.monotonic() + timeout if timeout is not None else None
        # Persisted resolutions work across workers and survive browser refreshes.
        while True:
            self.check_connection()
            if resolution is None:
                message = await Chats.get_message_by_id_and_message_id(
                    self.metadata['chat_id'], self.metadata['message_id']
                )
                if not message:
                    raise ValueError('Agent conversation was removed')
                saved = next((i for i in message.get('output', []) if i.get('call_id') == call_id), {})
                resolution = saved.get('agent_resolution')
            if not resolution and deadline is not None and time.monotonic() >= deadline:
                resolution = {'action': 'reject', 'timed_out': True}
            if resolution:
                item['agent_resolution'] = resolution
                item['status'] = 'rejected' if resolution['action'] == 'reject' else 'completed'
                self.items.append(
                    {
                        'type': 'function_call_output',
                        'id': f'out_{call_id}',
                        'call_id': call_id,
                        'output': [{'type': 'input_text', 'text': json.dumps(resolution)}],
                        'status': 'completed',
                    }
                )
                await self.flush(force=True, persist=pending)
                return resolution
            await asyncio.sleep(0.5)
