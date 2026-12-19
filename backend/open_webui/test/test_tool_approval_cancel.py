import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from open_webui.utils import middleware, tool_approval


def call(call_id, status, **kwargs):
    return {'type': 'function_call', 'name': 'write', 'call_id': call_id, 'status': status, **kwargs}


@pytest.fixture
def message(monkeypatch):
    saved = {'role': 'assistant', 'done': False, 'output': []}

    @asynccontextmanager
    async def edit(chat_id, message_id):
        yield saved

    chat = SimpleNamespace(user_id='user', chat={})
    monkeypatch.setattr(tool_approval.Chats, 'edit_message_output', edit)
    monkeypatch.setattr(tool_approval.Chats, 'get_accessible_chat_by_id', AsyncMock(return_value=chat))
    monkeypatch.setattr(tool_approval, 'get_event_emitter', AsyncMock(return_value=None))
    return saved


@pytest.mark.asyncio
async def test_cancel_resumed_batch_closes_remaining_approvals(message, monkeypatch):
    message['output'] = [
        call('first', 'queued', approved=True),
        call('running', 'queued', approved=True),
        call('approved', 'queued', approved=True),
        call('waiting', 'queued'),
        call('last', 'requires_approval'),
    ]
    monkeypatch.setattr(middleware, 'ENABLE_FUNCTIONS', False)
    monkeypatch.setattr(middleware, 'get_event_emitter_and_caller', AsyncMock(return_value=(None, None)))
    execute = AsyncMock(side_effect=[({}, 'saved', None, None), asyncio.CancelledError])
    monkeypatch.setattr(middleware, 'execute_tool_call', execute)
    metadata = {'chat_id': 'chat', 'message_id': 'reply', 'params': {'tool_approval_mode': 'ask'}}

    with pytest.raises(asyncio.CancelledError):
        await middleware.resume_tool_calls(None, {'messages': []}, None, {'id': 'model'}, metadata, message)

    assert message['done'] is True
    output = message['output']
    assert not tool_approval.pending_tool_calls(output)
    assert [item['status'] for item in output[:5]] == ['completed', 'incomplete', 'rejected', 'rejected', 'rejected']
    assert 'approved' not in output[2]
    assert [(item['call_id'], item['status']) for item in output[5:]] == [
        ('first', 'completed'),
        ('running', 'incomplete'),
    ]


@pytest.mark.asyncio
async def test_done_message_cannot_be_reopened_by_stale_approval(message):
    message.update(done=True, output=[call('waiting', 'pending')])
    form = tool_approval.ResolveToolCallForm(call_id='waiting', action='approve')
    with pytest.raises(HTTPException) as error:
        await tool_approval.resolve_tool_call_output('chat', 'reply', form, SimpleNamespace(id='user'))
    assert error.value.status_code == 409
    assert message['done'] is True


@pytest.mark.asyncio
async def test_successful_call_leaves_next_approval_resolvable(message):
    message['output'] = [call('first', 'in_progress'), call('next', 'queued')]
    result = {'type': 'function_call_output', 'call_id': 'first', 'status': 'completed'}
    await tool_approval.complete_tool_call('chat', 'reply', call('first', 'completed'), result)
    assert message['done'] is False
    assert message['output'][1]['status'] == 'pending'
    form = tool_approval.ResolveToolCallForm(call_id='next', action='approve')
    resolution = await tool_approval.resolve_tool_call_output('chat', 'reply', form, SimpleNamespace(id='user'))
    assert resolution['resume'] == 'tools'
