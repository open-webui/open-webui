import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from open_webui.utils import middleware
from starlette.responses import StreamingResponse


@pytest.mark.asyncio
@pytest.mark.parametrize(('mode', 'name'), [('full', 'write'), ('auto', 'write'), ('full', 'delegate_task')])
async def test_stop_keeps_finished_tool_in_cancel_event_and_history(monkeypatch, mode, name):
    calls = [
        {'index': index, 'id': call_id, 'function': {'name': name, 'arguments': '{}'}}
        for index, call_id in enumerate(('first', 'second'))
    ]

    async def stream():
        chunk = {'choices': [{'delta': {'tool_calls': calls}, 'finish_reason': 'tool_calls'}]}
        yield f'data: {json.dumps(chunk)}\n\n'

    save = AsyncMock()
    emit = AsyncMock()
    monkeypatch.setattr(middleware.Chats, 'get_message_by_id_and_message_id', AsyncMock(return_value={}))
    monkeypatch.setattr(middleware.Chats, 'upsert_message_to_chat_by_id_and_message_id', save)
    monkeypatch.setattr(middleware.Config, 'get', AsyncMock(return_value=None))
    monkeypatch.setattr(middleware, 'get_system_oauth_token', AsyncMock(return_value=None))
    monkeypatch.setattr(middleware, 'ENABLE_FUNCTIONS', False)
    monkeypatch.setattr(middleware, 'requires_tool_approval', AsyncMock(return_value=False))

    tool = AsyncMock(side_effect=['written', asyncio.CancelledError])
    ctx = {
        'request': SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=None)), state=SimpleNamespace()),
        'user': SimpleNamespace(id='user'),
        'model': {'id': 'model'},
        'form_data': {'model': 'model', 'messages': [{'role': 'user', 'content': 'Run both'}]},
        'metadata': {
            'chat_id': 'chat',
            'message_id': 'reply',
            'params': {'tool_approval_mode': mode},
            'tools': {name: {'callable': tool}},
        },
        'events': [],
        'event_emitter': emit,
        'event_caller': None,
    }
    with pytest.raises(asyncio.CancelledError):
        await middleware.streaming_chat_response_handler(StreamingResponse(stream()), ctx)

    assert tool.await_count == 2
    saved = save.await_args.args[2]
    assert saved['done'] is True
    output = saved['output']
    emit.assert_awaited_with({'type': 'chat:runs:cancel', 'data': {'output': output}})
    assert [item['status'] for item in output if item['type'] == 'function_call'] == ['completed', 'incomplete']
    results = [item for item in output if item['type'] == 'function_call_output']
    assert [item['call_id'] for item in results] == ['first']
    assert middleware.convert_output_to_messages(output)[-1] == {
        'role': 'tool',
        'tool_call_id': 'first',
        'content': 'written',
    }
