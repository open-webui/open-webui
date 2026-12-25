import importlib.util
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).parents[4] / 'backend/open_webui/utils/agents/workspace.py'
_SPEC = importlib.util.spec_from_file_location('agent_workspace', _MODULE_PATH)
_workspace = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_workspace)
resolve_agent_cwd = _workspace.resolve_agent_cwd


@pytest.mark.asyncio
async def test_moved_saved_workspace_falls_back_to_current_folder():
    calls = []

    async def read(path, **kwargs):
        calls.append((path, kwargs))
        return None

    cwd = await resolve_agent_cwd(
        {'cwd': '/home/user/project-a'},
        {'initial_machine_cwd': '/home/user/project-b'},
        read,
    )

    assert cwd == '/home/user/project-b'
    assert calls == [
        ('/files/cwd', {'method': 'POST', 'body': {'path': '/home/user/project-a'}})
    ]


@pytest.mark.asyncio
async def test_existing_saved_workspace_is_preserved():
    async def read(path, **kwargs):
        return {'cwd': '/home/user/project-a'}

    cwd = await resolve_agent_cwd(
        {'cwd': '/home/user/project-a'},
        {'initial_machine_cwd': '/home/user/project-b'},
        read,
    )

    assert cwd == '/home/user/project-a'


@pytest.mark.asyncio
async def test_invalid_saved_workspace_uses_machine_cwd_without_initial_folder():
    calls = []

    async def read(path, **kwargs):
        calls.append((path, kwargs))
        if kwargs.get('method') == 'POST':
            return None
        return {'cwd': '/home/user/project-b'}

    cwd = await resolve_agent_cwd({'cwd': '/home/user/project-a'}, {}, read)

    assert cwd == '/home/user/project-b'
    assert calls == [
        ('/files/cwd', {'method': 'POST', 'body': {'path': '/home/user/project-a'}}),
        ('/files/cwd', {}),
    ]
