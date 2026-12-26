import asyncio
import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch



def _load_runner_module():
    """Load backend/open_webui/utils/agents/runner.py without requiring full app startup dependencies."""
    repo_root = Path(__file__).resolve().parents[4]
    runner_path = repo_root / 'backend' / 'open_webui' / 'utils' / 'agents' / 'runner.py'

    try:
        import open_webui.utils.agents.runner as runner_mod

        return runner_mod
    except Exception:
        pass

    # Provide lightweight package/module stubs only for missing heavy dependencies
    # so the real runner.py source file executes directly in offline unit tests.
    stub_modules = {}

    def ensure_pkg(name):
        if name not in sys.modules:
            mod = types.ModuleType(name)
            mod.__path__ = []
            sys.modules[name] = mod
            stub_modules[name] = mod
        return sys.modules[name]

    def ensure_mod(name, attrs):
        if name not in sys.modules:
            mod = types.ModuleType(name)
            sys.modules[name] = mod
            stub_modules[name] = mod
        else:
            mod = sys.modules[name]
        if name in stub_modules:
            for k, v in attrs.items():
                setattr(mod, k, v)
        return mod

    for pkg in (
        'open_webui',
        'open_webui.models',
        'open_webui.routers',
        'open_webui.utils',
        'open_webui.utils.access_control',
        'open_webui.utils.agents',
        'open_webui.utils.machines',
    ):
        ensure_pkg(pkg)

    ensure_mod(
        'open_webui.events',
        {'EVENTS': SimpleNamespace(MESSAGE_CREATED='message.created'), 'publish_event': AsyncMock()},
    )
    ensure_mod('open_webui.routers.mcp', {'turns': {}})
    ensure_mod(
        'open_webui.utils.machines',
        {
            'machine_id_of': lambda x: x.get('machine_id'),
            'get_machine_file': AsyncMock(return_value=b''),
            'get_machine_json': AsyncMock(return_value={'cwd': '/workspace'}),
            'upload_files_to_machine': AsyncMock(),
        },
    )
    ensure_mod('open_webui.utils.machines.tunnel', {'get_tunnel': AsyncMock(return_value=None)})
    ensure_mod('open_webui.models.chats', {'Chats': SimpleNamespace()})
    ensure_mod('open_webui.models.folders', {'Folders': SimpleNamespace()})
    ensure_mod('open_webui.utils.access_control.folders', {'has_folder_access': AsyncMock(return_value=True)})
    ensure_mod(
        'open_webui.utils.chat_id',
        {'is_saved_chat_id': lambda cid: bool(cid and not str(cid).startswith('local:'))},
    )
    ensure_mod(
        'open_webui.utils.middleware',
        {
            'convert_url_images_to_base64': AsyncMock(side_effect=lambda form_data, user=None: form_data),
            'publish_chat_finished_event': AsyncMock(),
        },
    )
    ensure_mod('open_webui.utils.misc', {'get_message_list': lambda m, p: []})
    ensure_mod(
        'open_webui.utils.payload',
        {'resolve_system_prompt': AsyncMock(side_effect=lambda s, m=None, u=None: s or '')},
    )
    ensure_mod(
        'open_webui.utils.subagents',
        {'get_queued_messages': AsyncMock(return_value=[]), 'insert_queued_turn': AsyncMock(return_value=None)},
    )
    ensure_mod(
        'open_webui.utils.agents.session',
        {'get_resume_point': AsyncMock(return_value=(None, False, False)), 'instance_user_id_of': lambda x: None},
    )
    ensure_mod('open_webui.utils.agents.output', {'Output': MagicMock()})
    ensure_mod('open_webui.utils.agents.transport', {'MachineTransport': MagicMock()})
    for provider in ('acp', 'codex', 'claude_code', 'pi'):
        ensure_mod(f'open_webui.utils.agents.{provider}', {'run': AsyncMock()})

    spec = importlib.util.spec_from_file_location('open_webui.utils.agents.runner', runner_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules['open_webui.utils.agents.runner'] = module
    spec.loader.exec_module(module)
    return module


runner = _load_runner_module()


def _make_fake_output():
    output = SimpleNamespace(
        metadata={},
        items=[],
        content='done',
        state={},
        can_steer=lambda: False,
        flush=AsyncMock(),
    )
    return output


def _make_fake_transport():
    return SimpleNamespace(
        user_id='user-1',
        raise_if_failed=lambda: None,
        start=AsyncMock(return_value={'id': 'sess-1'}),
        close=AsyncMock(),
    )


async def _run_agent_with_folder(
    *,
    chat_folder_id='folder-1',
    metadata_folder_id=None,
    folder_obj=None,
    has_access=True,
    user_role='user',
    messages=None,
    resolve_side_effect=None,
):
    chat = SimpleNamespace(id='chat-1', folder_id=chat_folder_id)
    user = SimpleNamespace(id='user-1', role=user_role)
    metadata = {
        'chat_id': 'chat-1',
        'message_id': 'msg-assistant-1',
        'user_message': {'id': 'msg-user-1', 'content': 'Hello agent'},
        'initial_machine_cwd': '/workspace',
        'params': {'tool_approval_mode': 'full'},
    }
    if metadata_folder_id is not None:
        metadata['folder_id'] = metadata_folder_id

    form_data = {
        'messages': messages if messages is not None else [{'role': 'user', 'content': 'Hello agent'}],
        'params': {},
    }
    model = {
        'agent': {
            'provider': 'codex',
            'machine_id': 'machine-1',
            'model': 'gpt-5',
        }
    }
    request = SimpleNamespace()
    transport = _make_fake_transport()
    output = _make_fake_output()
    provider_mock = AsyncMock()
    resolve_mock = AsyncMock(side_effect=resolve_side_effect or (lambda s, m=None, u=None: s or ''))
    has_access_mock = AsyncMock(return_value=has_access)
    get_folder_mock = AsyncMock(return_value=folder_obj)

    chats_mock = SimpleNamespace(
        get_accessible_chat_by_id=AsyncMock(return_value=chat),
        get_messages_map_by_chat_id=AsyncMock(return_value={}),
        get_chat_title_by_id=AsyncMock(return_value='Test Chat'),
    )
    folders_mock = SimpleNamespace(get_folder_by_id=get_folder_mock)

    with (
        patch.object(runner, 'Chats', chats_mock),
        patch.object(runner, 'Folders', folders_mock),
        patch.object(runner, 'has_folder_access', has_access_mock),
        patch.object(runner, 'resolve_system_prompt', resolve_mock),
        patch.object(runner, 'MachineTransport', SimpleNamespace(resolve=AsyncMock(return_value=transport))),
        patch.object(runner, 'Output', MagicMock(return_value=output)),
        patch.object(runner, 'upload_files_to_machine', AsyncMock()),
        patch.object(runner, 'convert_url_images_to_base64', AsyncMock(return_value=form_data)),
        patch.object(runner, 'get_tunnel', AsyncMock(return_value=None)),
        patch.object(runner, 'publish_chat_finished_event', AsyncMock()),
        patch.object(runner, 'provider_runner', return_value=provider_mock),
        patch.object(runner, 'steer_queued_messages', AsyncMock()),
    ):
        result = await runner.run(request, form_data, user, metadata, model)

    return {
        'result': result,
        'transport': transport,
        'provider': provider_mock,
        'resolve_mock': resolve_mock,
        'has_access_mock': has_access_mock,
        'get_folder_mock': get_folder_mock,
    }


def test_agent_receives_folder_system_prompt():
    folder = SimpleNamespace(id='folder-1', data={'system_prompt': 'Always answer in Spanish.'})
    out = asyncio.run(_run_agent_with_folder(folder_obj=folder))

    assert out['result'] == {'status': True, 'chat_id': 'chat-1'}
    start_options = out['transport'].start.call_args.args[1]
    provider_options = out['provider'].call_args.args[4]
    assert start_options['instructions'] == 'Always answer in Spanish.'
    assert provider_options['instructions'] == 'Always answer in Spanish.'
    out['resolve_mock'].assert_awaited_once()


def test_agent_combines_folder_and_existing_system_prompt_without_duplication():
    folder = SimpleNamespace(id='folder-1', data={'system_prompt': 'Folder instructions'})
    messages = [
        {'role': 'system', 'content': 'Chat instructions'},
        {'role': 'user', 'content': 'Hello agent'},
    ]
    out = asyncio.run(_run_agent_with_folder(folder_obj=folder, messages=messages))

    start_options = out['transport'].start.call_args.args[1]
    assert start_options['instructions'] == 'Folder instructions\n\nChat instructions'


def test_agent_avoids_duplicate_when_folder_prompt_already_in_messages():
    folder = SimpleNamespace(id='folder-1', data={'system_prompt': 'Folder instructions'})
    messages = [
        {'role': 'system', 'content': 'Folder instructions'},
        {'role': 'user', 'content': 'Hello agent'},
    ]
    out = asyncio.run(_run_agent_with_folder(folder_obj=folder, messages=messages))

    start_options = out['transport'].start.call_args.args[1]
    assert start_options['instructions'] == 'Folder instructions'


def test_agent_resolves_template_variables_in_folder_system_prompt():
    folder = SimpleNamespace(id='folder-1', data={'system_prompt': 'Hello {{USER_NAME}}'})
    out = asyncio.run(
        _run_agent_with_folder(
            folder_obj=folder,
            resolve_side_effect=lambda s, m=None, u=None: s.replace('{{USER_NAME}}', 'Alice'),
        )
    )

    start_options = out['transport'].start.call_args.args[1]
    assert start_options['instructions'] == 'Hello Alice'


def test_agent_no_regression_when_folder_has_no_system_prompt():
    folder = SimpleNamespace(id='folder-1', data={})
    messages = [
        {'role': 'system', 'content': 'Existing chat system prompt'},
        {'role': 'user', 'content': 'Hello agent'},
    ]
    out = asyncio.run(_run_agent_with_folder(folder_obj=folder, messages=messages))

    start_options = out['transport'].start.call_args.args[1]
    assert start_options['instructions'] == 'Existing chat system prompt'
    out['resolve_mock'].assert_not_awaited()


def test_agent_no_regression_when_chat_not_in_folder():
    out = asyncio.run(_run_agent_with_folder(chat_folder_id=None, metadata_folder_id=None))

    start_options = out['transport'].start.call_args.args[1]
    assert start_options['instructions'] == ''
    out['get_folder_mock'].assert_not_awaited()


def test_agent_respects_folder_read_access_and_admin_override():
    folder = SimpleNamespace(id='folder-1', data={'system_prompt': 'Secret folder prompt'})

    denied = asyncio.run(_run_agent_with_folder(folder_obj=folder, has_access=False, user_role='user'))
    assert denied['transport'].start.call_args.args[1]['instructions'] == ''
    denied['has_access_mock'].assert_awaited_once()

    admin = asyncio.run(_run_agent_with_folder(folder_obj=folder, has_access=False, user_role='admin'))
    assert admin['transport'].start.call_args.args[1]['instructions'] == 'Secret folder prompt'
    admin['has_access_mock'].assert_not_awaited()


def test_agent_falls_back_to_metadata_folder_id():
    folder = SimpleNamespace(id='folder-meta', data={'system_prompt': 'Metadata folder prompt'})
    out = asyncio.run(
        _run_agent_with_folder(chat_folder_id=None, metadata_folder_id='folder-meta', folder_obj=folder)
    )

    assert out['transport'].start.call_args.args[1]['instructions'] == 'Metadata folder prompt'
    out['get_folder_mock'].assert_awaited_once_with('folder-meta')
