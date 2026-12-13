import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from open_webui.routers.machines import SSH_MACHINE_ID, Pinned
from open_webui.utils import runtimes
from open_webui.utils.auth import get_admin_user
from open_webui.utils.machines import managed
from open_webui.utils.machines.managed import describe
from pydantic import BaseModel, Field

router = APIRouter()

_tasks: set[asyncio.Task] = set()


class TargetForm(BaseModel):
    id: str = Field(pattern=SSH_MACHINE_ID)
    ssh: Pinned | None = None


class PullForm(BaseModel):
    repo: str = Field(max_length=200)
    stem: str = Field(max_length=200)


class InstallForm(TargetForm):
    type: Literal['llama.cpp', 'ollama']
    name: str = Field('', max_length=100)
    port: int = Field(ge=1, le=65535)


def _fail(error: BaseException):
    raise HTTPException(404 if str(error) == 'Unknown runtime.' else 400, describe(error))


def _host_entry(form: TargetForm) -> dict:
    return {'id': form.id, 'ssh': form.ssh.model_dump()} if form.ssh else {'id': form.id, 'local': {}}


def _public(runtime: dict) -> dict:
    return {**runtime, 'url': runtimes.url(runtime), 'connection': runtimes.TYPES[runtime['type']]['connection']}


@router.post('/probe')
async def probe(form: TargetForm, user=Depends(get_admin_user)):
    try:
        entry = _host_entry(form)
        async with await managed.open_host(entry) as host:
            info = await runtimes.probe(host, entry)
    except Exception as error:
        _fail(error)
    offers = await runtimes.offers(info)
    return {
        'system': runtimes.describe_system(info),
        'runtimes': [
            {**{k: v for k, v in offer.items() if k != 'files'}, 'port': int(info['port'])}
            for type, offer in offers.items()
        ],
    }


@router.get('/')
async def list_runtimes(user=Depends(get_admin_user)):
    return [_public(runtime) for runtime in await runtimes.list_runtimes()]


@router.post('/')
async def install(request: Request, form: InstallForm, user=Depends(get_admin_user)):
    if any(r.get('id') == form.id and r.get('status') != 'error' for r in await runtimes.list_runtimes()):
        raise HTTPException(409, 'A runtime with this id already exists.')
    runtime = {
        **_host_entry(form),
        'type': form.type,
        'name': form.name.strip() or runtimes.TYPES[form.type]['name'],
        'port': form.port,
    }
    _start(runtimes.install(request, runtime, user.id))
    return {'id': form.id, 'status': 'installing', 'url': runtimes.url(runtime)}


def _start(coroutine):
    task = asyncio.create_task(coroutine)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class EnabledForm(BaseModel):
    enabled: bool


@router.post('/{runtime_id}/enabled')
async def set_enabled(request: Request, runtime_id: str, form: EnabledForm, user=Depends(get_admin_user)):
    try:
        await runtimes.set_enabled(request, runtime_id, form.enabled)
    except Exception as error:
        _fail(error)
    return {'status': True}


@router.post('/{runtime_id}/update')
async def update(request: Request, runtime_id: str, user=Depends(get_admin_user)):
    try:
        runtime = await runtimes.get_runtime(runtime_id)
        if runtime.get('status') != 'ready':
            raise runtimes.MachineError('Only an installed runtime can be updated.')
        version = await runtimes.latest_version(runtime)
    except Exception as error:
        _fail(error)
    if version and version == runtime.get('version'):
        return {'updating': False, 'version': version}
    _start(runtimes.install(request, runtime, user.id))
    return {'updating': True, 'version': version}


@router.post('/{runtime_id}/restart')
async def restart(runtime_id: str, user=Depends(get_admin_user)):
    try:
        await runtimes.restart(runtime_id)
    except Exception as error:
        _fail(error)
    return {'status': True}


@router.get('/{runtime_id}/logs')
async def runtime_logs(runtime_id: str, lines: int = 200, user=Depends(get_admin_user)):
    try:
        await runtimes.get_runtime(runtime_id)
    except Exception as error:
        _fail(error)
    lines = runtimes.follow_logs(runtime_id, min(max(lines, 1), 2000))
    return StreamingResponse((json.dumps(line) + '\n' async for line in lines), media_type='application/x-ndjson')


@router.delete('/{runtime_id}')
async def uninstall(request: Request, runtime_id: str, force: bool = False, user=Depends(get_admin_user)):
    try:
        await runtimes.uninstall(request, runtime_id)
    except Exception as error:
        if not force or str(error) == 'Unknown runtime.':
            _fail(error)
        await runtimes.remove(request, runtime_id)
    return {'status': True}


async def _llama_runtime(runtime_id: str) -> dict:
    try:
        runtime = await runtimes.get_runtime(runtime_id)
    except Exception as error:
        _fail(error)
    if runtime['type'] == 'ollama' or runtime.get('status') != 'ready':
        raise HTTPException(400, 'Models are pulled onto an installed llama.cpp runtime.')
    return runtime


@router.get('/huggingface/search')
async def huggingface_search(q: str = '', user=Depends(get_admin_user)):
    try:
        return await runtimes.huggingface_search(q.strip()[:200])
    except Exception as error:
        _fail(error)


@router.get('/huggingface')
async def huggingface_variants(repo: str, user=Depends(get_admin_user)):
    try:
        return await runtimes.huggingface_variants(repo.strip())
    except Exception as error:
        _fail(error)


@router.get('/{runtime_id}/models')
async def list_models(runtime_id: str, user=Depends(get_admin_user)):
    await _llama_runtime(runtime_id)
    try:
        return await runtimes.list_models(runtime_id)
    except Exception as error:
        _fail(error)


@router.get('/{runtime_id}/models/{name}')
async def model_info(runtime_id: str, name: str, user=Depends(get_admin_user)):
    await _llama_runtime(runtime_id)
    try:
        return await runtimes.model_info(runtime_id, name)
    except Exception as error:
        _fail(error)


@router.post('/{runtime_id}/models')
async def pull_model(request: Request, runtime_id: str, form: PullForm, user=Depends(get_admin_user)):
    await _llama_runtime(runtime_id)
    try:
        runtimes.start_pull(request, runtime_id, form.repo.strip(), form.stem, user.id)
    except Exception as error:
        raise HTTPException(409, describe(error))
    return {'status': 'downloading'}


@router.delete('/{runtime_id}/models/pull')
async def cancel_pull(runtime_id: str, user=Depends(get_admin_user)):
    await _llama_runtime(runtime_id)
    try:
        await runtimes.cancel_pull(runtime_id)
    except Exception as error:
        _fail(error)
    return {'status': True}


@router.delete('/{runtime_id}/models/{name}')
async def delete_model(request: Request, runtime_id: str, name: str, user=Depends(get_admin_user)):
    await _llama_runtime(runtime_id)
    try:
        await runtimes.delete_model(request, runtime_id, name)
    except Exception as error:
        _fail(error)
    return {'status': True}
