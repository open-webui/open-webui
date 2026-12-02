import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from open_webui.tools.builtin import run_program


def _make_metadata(notes_tool: AsyncMock | None = None) -> dict:
    tools = {}
    if notes_tool is not None:
        tools['create_note'] = {
            'callable': notes_tool,
            'spec': {'name': 'create_note', 'parameters': {'properties': {}}},
        }
    return {'tools': tools}


def _make_request() -> SimpleNamespace:
    return SimpleNamespace(
        state=SimpleNamespace(direct=False, token=None, model={'id': 'test-model'}, metadata={}),
        app=SimpleNamespace(state=SimpleNamespace(config=SimpleNamespace())),
    )


def _make_user() -> dict:
    return {
        'id': 'user-1',
        'name': 'Test User',
        'email': 'test@example.com',
        'role': 'user',
        'last_active_at': 0,
        'updated_at': 0,
        'created_at': 0,
    }


@pytest.mark.asyncio
async def test_run_program_serializes_set_result_and_preserves_stdout():
    notes_tool = AsyncMock(return_value='{"id": "note-1"}')
    code = (
        'await call_tool("create_note", {"title": "Croatia", "content": "Notes"})\n'
        'print("wrote it")\n'
        'return {"Pula", "Split"}\n'
    )

    async def fake_execute_tool_call(_form_data, metadata, _event_caller, tool_call):
        fn = metadata['tools'][tool_call['name']]['callable']
        args = json.loads(tool_call['arguments'])
        return tool_call['call_id'], await fn(**args), [], None

    async def fake_process_tool_result(_request, _name, result, _tool_type, _metadata, _user):
        return result, [], []

    with (
        patch('open_webui.tools.builtin.Config.get', new=AsyncMock(return_value=10.0)),
        patch('open_webui.utils.middleware.execute_tool_call', side_effect=fake_execute_tool_call),
        patch('open_webui.utils.middleware.process_tool_result', side_effect=fake_process_tool_result),
    ):
        raw = await run_program(
            code=code,
            __request__=_make_request(),
            __user__=_make_user(),
            __metadata__=_make_metadata(notes_tool),
        )

    payload = json.loads(raw)
    assert payload['status'] == 'success'
    assert payload['stdout'] == 'wrote it\n'
    assert payload['stderr'] == ''
    assert set(payload['result']) == {'Pula', 'Split'}
    notes_tool.assert_awaited_once_with(title='Croatia', content='Notes')


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('code', 'check'),
    [
        (
            'import datetime\nreturn datetime.date(2026, 12, 2)\n',
            lambda value: value == '2026-12-02',
        ),
        (
            'return {"cities": frozenset(["Split"]), "pair": (1, {"Zadar"})}\n',
            lambda value: value == {'cities': ['Split'], 'pair': [1, ['Zadar']]},
        ),
        (
            'import datetime\nreturn {1: {"a"}, 2: datetime.date(2026, 12, 2)}\n',
            lambda value: value == {'1': ['a'], '2': '2026-12-02'},
        ),
        (
            'return b"raw-bytes"\n',
            lambda value: isinstance(value, str) and 'raw-bytes' in value,
        ),
    ],
)
async def test_run_program_preserves_date_and_normalizes_non_json_types(code, check):
    with patch('open_webui.tools.builtin.Config.get', new=AsyncMock(return_value=10.0)):
        raw = await run_program(
            code=code,
            __request__=_make_request(),
            __user__=_make_user(),
            __metadata__=_make_metadata(),
        )

    payload = json.loads(raw)
    assert payload['status'] == 'success'
    assert check(payload['result'])
