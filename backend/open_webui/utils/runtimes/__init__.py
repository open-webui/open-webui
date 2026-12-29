import asyncio
import base64
import logging
import re
import shlex
import struct
from contextlib import suppress
from functools import partial
from pathlib import Path
from urllib.parse import urlencode

import aiohttp
import asyncssh
from fastapi import HTTPException
from open_webui.env import DATA_DIR, DOCKER, VERSION
from open_webui.models.config import Config
from open_webui.utils.machines import MachineError, local, managed, ssh
from open_webui.utils.machines.managed import describe
from open_webui.utils.session_pool import RUNTIME_HOST_SUFFIX, get_session

log = logging.getLogger(__name__)

RUNTIMES = 'runtimes'
PROBE = Path(__file__).with_name('probe.sh').read_text()
INSTALL = Path(__file__).with_name('install.sh').read_text()
PULL = Path(__file__).with_name('pull.sh').read_text()
TYPES = {
    'llama.cpp': {
        'name': 'llama.cpp',
        'website': 'https://github.com/ggml-org/llama.cpp',
        'connection': 'openai',
        'path': '/v1',
        'ready': '/v1/models',
        'releases': 'https://github.com/ggml-org/llama.cpp/releases/download/',
    },
    'ollama': {
        'name': 'Ollama',
        'website': 'https://ollama.com',
        'connection': 'ollama',
        'path': '',
        'ready': '/api/version',
        'releases': 'https://github.com/ollama/ollama/releases/download/',
    },
}


def models_dir(runtime: dict) -> str:
    return _in_data_dir(runtime, 'models') or runtime['root'].rsplit('/', 1)[0] + '/models'


def _in_data_dir(runtime: dict, name: str) -> str:
    return str(Path(DATA_DIR).resolve() / name) if DOCKER and not runtime.get('ssh') else ''


def url(runtime: dict) -> str:
    return f'http://{runtime["id"].replace("_", "-")}{RUNTIME_HOST_SUFFIX}{TYPES[runtime["type"]]["path"]}'


async def list_runtimes() -> list[dict]:
    return [r for r in await Config.get(RUNTIMES, []) or [] if r.get('type') in TYPES]


async def get_runtime(runtime_id: str) -> dict:
    for runtime in await list_runtimes():
        if runtime.get('id') == runtime_id:
            return runtime
    raise MachineError('Unknown runtime.')


async def save_runtime(entry: dict):
    runtimes = [r for r in await list_runtimes() if r.get('id') != entry['id']]
    await Config.upsert({RUNTIMES: [*runtimes, entry]})


async def update_state(runtime_id: str, **fields):
    await Config.upsert(
        {RUNTIMES: [{**r, **fields} if r.get('id') == runtime_id else r for r in await list_runtimes()]}
    )


async def probe(host, runtime: dict) -> dict:
    output = await host.sh(f'RUNTIMES={shlex.quote(_in_data_dir(runtime, "runtimes"))}\n{PROBE}')
    return dict(line.split('=', 1) for line in output.splitlines() if '=' in line)


def describe_system(info: dict) -> str:
    return ' · '.join(filter(None, [f'{info.get("os", "")} {info.get("arch", "")}'.strip(), info.get('gpu')]))


def _machine(info: dict) -> dict:
    machine = {
        'os': info.get('os', '').lower(),
        'arch': {'x86_64': 'x64', 'aarch64': 'arm64'}.get(info.get('arch', ''), info.get('arch', '')),
    }
    if cuda := (info.get('cuda') or '').split('.')[0]:
        machine['cuda'] = cuda
    if info.get('rocm'):
        machine['rocm'] = 'true'
    if info.get('vulkan'):
        machine['vulkan'] = 'true'
    return machine


async def offers(info: dict, only: str | None = None) -> dict[str, dict]:
    from open_webui.routers.configs import get_catalog

    try:
        answer = await get_catalog(f'v1/runtimes{"/" + only if only else ""}?{urlencode(_machine(info))}')
        found, error = {a['id']: a for a in ([answer] if only else answer['runtimes'])}, None
    except HTTPException as e:
        found, error = {}, f"Couldn't reach the Open WebUI catalog: {e.detail}"
    result = {}
    for type in [only] if only else TYPES:
        offer = {'type': type, 'name': TYPES[type]['name'], 'website': TYPES[type]['website']}
        offer.update(available=False, reason=error, build=None)
        entry = found.get(type) or {}
        build = entry.get('build')
        missing = [tool for tool in ('curl', 'tar', *(build or {}).get('tools', [])) if not info.get(tool)]
        if error:
            pass
        elif not build:
            offer['reason'] = entry.get('reason') or 'Not in the Open WebUI catalog.'
        elif missing:
            offer['reason'] = f'Install {" and ".join(missing)} on this computer first.'
        elif not all(file['url'].startswith(TYPES[type]['releases']) for file in build['files']):
            offer['reason'] = f"The catalog offered a download from outside {TYPES[type]['name']}'s releases."
        else:
            offer.update(available=True, build=build['label'], version=entry['version'], files=build['files'])
        result[type] = offer
    return result


async def emit_step(admin_id: str, runtime_id: str, value: str, **extra):
    from open_webui.socket.main import emit_to_users

    await emit_to_users(
        'events', {'data': {'type': 'runtimes:progress', 'id': runtime_id, 'step': value, **extra}}, [admin_id]
    )


async def _run_install(host, runtime: dict, files: list[dict], on_step) -> str:
    settings = {
        'ID': runtime['id'],
        'TYPE': runtime['type'],
        'FILES': ' '.join(f'{file["url"]} {file["sha256"]}' for file in files),
        'PORT': str(runtime['port']),
        'READY': TYPES[runtime['type']]['ready'],
        'RUNTIMES': _in_data_dir(runtime, 'runtimes'),
        'MODELS': _in_data_dir(runtime, 'models'),
    }
    script = ''.join(f'{name}={shlex.quote(value)}\n' for name, value in settings.items()) + INSTALL
    proc = await host.start(script)
    root, error, tail = None, None, []
    try:
        async with asyncio.timeout(2700):
            async for line in proc.lines():
                line = line.rstrip('\n')
                tail = [*tail[-79:], line]
                if not line.startswith('OPEN_WEBUI:'):
                    continue
                _, name, value = line.split(':', 2)
                if name == 'step':
                    await on_step(value)
                elif name == 'root':
                    root = value
                elif name == 'error':
                    error = value
            status = await proc.wait()
    finally:
        proc.close()
    if status != 0 or not root:
        raise MachineError(error or '\n'.join(tail) or 'Install failed.')
    runtimes = _in_data_dir(runtime, 'runtimes')
    if not (root == f'{runtimes}/{runtime["id"]}' if runtimes else host.valid_root(root, runtime['id'])):
        raise MachineError(f'Unexpected install path: {root}')
    return root


async def _set_connection(request, runtime: dict, present: bool):
    from open_webui.routers import ollama, openai

    link = url(runtime)
    provider = TYPES[runtime['type']]['connection']
    base, configs_key = (
        ('openai.api_base_urls', 'openai.api_configs')
        if provider == 'openai'
        else ('ollama.base_urls', 'ollama.api_configs')
    )
    values = await Config.get_many(base, configs_key, 'openai.api_keys')
    urls, configs = list(values.get(base) or []), dict(values.get(configs_key) or {})
    keys = list(values.get('openai.api_keys') or [])
    if present == (link in urls):
        return
    if present:
        urls.append(link)
        configs[str(len(urls) - 1)] = {}
        keys = [*keys[: len(urls) - 1], *[''] * (len(urls) - 1 - len(keys)), '']
    else:
        idx = urls.index(link)
        urls.pop(idx)
        configs = {str(i): configs.get(str(i if i < idx else i + 1), {}) for i in range(len(urls))}
        keys = [key for i, key in enumerate(keys) if i != idx]
    await Config.upsert(
        {base: urls, configs_key: configs, **({'openai.api_keys': keys} if provider == 'openai' else {})}
    )
    await (openai if provider == 'openai' else ollama).clear_models_cache(request)


async def install(request, runtime: dict, admin_id: str):
    step = partial(emit_step, admin_id, runtime['id'])
    runtime = {**runtime, 'status': 'installing', 'error': None}
    await save_runtime(runtime)
    try:
        if runtime.get('ssh'):
            await ssh.attach_secret(runtime['id'])
        await step('connect')
        async with await managed.open_host(runtime) as host:
            await step('detect')
            offer = (await offers(await probe(host, runtime), runtime['type']))[runtime['type']]
            if not offer['available']:
                raise MachineError(offer['reason'])
            root = await _run_install(host, runtime, offer['files'], step)
        await save_runtime(
            {**runtime, 'root': root, 'build': offer['build'], 'version': offer.get('version'), 'status': 'ready'}
        )
        if serves(runtime):
            await _set_connection(request, runtime, True)
        else:
            await stop({**runtime, 'root': root})
        await step('ready')
    except Exception as error:
        log.exception('Installing runtime %s failed', runtime['id'])
        await update_state(runtime['id'], status='error', error=describe(error))
        await step('error', message=describe(error))


def serves(runtime: dict) -> bool:
    return runtime.get('enabled', True)


async def stop(runtime: dict):
    await reach.disconnect(runtime['id'])
    async with await managed.open_host(runtime) as host:
        await host.sh(f'{shlex.quote(runtime["root"] + "/stop.sh")}\n')


async def set_enabled(request, runtime_id: str, enabled: bool):
    runtime = {**await get_runtime(runtime_id), 'enabled': enabled}
    await update_state(runtime_id, enabled=enabled)
    await _set_connection(request, runtime, serves(runtime))
    if not enabled:
        await stop(runtime)


async def latest_version(runtime: dict) -> str | None:
    async with await managed.open_host(runtime) as host:
        offer = (await offers(await probe(host, runtime), runtime['type']))[runtime['type']]
    if not offer['available']:
        raise MachineError(offer['reason'])
    return offer.get('version')


async def follow_logs(runtime_id: str, lines: int = 200):
    runtime = await get_runtime(runtime_id)
    path = shlex.quote(runtime['root'] + '/server.log')
    async with await managed.open_host(runtime) as host:
        proc = await host.start(f'exec tail -n {int(lines)} -F {path} 2>/dev/null\n')
        try:
            async for line in proc.lines():
                yield line
        finally:
            proc.close()


async def restart(runtime_id: str):
    runtime = await get_runtime(runtime_id)
    root = runtime['root']
    await reach.disconnect(runtime_id)
    async with await managed.open_host(runtime) as host:
        await host.sh(f'{shlex.quote(root + "/stop.sh")}\n{shlex.quote(root + "/start.sh")}\n')


async def uninstall(request, runtime_id: str):
    runtime = await get_runtime(runtime_id)
    root = runtime.get('root')
    if root:
        async with await managed.open_host(runtime) as host:
            stop, folder, parent = (shlex.quote(path) for path in (root + '/stop.sh', root, root.rsplit('/', 1)[0]))
            await host.sh(f'{stop} || true\nrm -rf {folder}\nrmdir {parent} 2>/dev/null || true\n')
    await remove(request, runtime_id)


async def remove(request, runtime_id: str):
    await _set_connection(request, await get_runtime(runtime_id), False)
    await Config.upsert({RUNTIMES: [r for r in await list_runtimes() if r.get('id') != runtime_id]})
    await reach.drop(runtime_id)
    await ssh.delete_secret(runtime_id)


REPO_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+')
PATH_RE = re.compile(r'[A-Za-z0-9._+/-]+')
NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]*')
SHARD_RE = re.compile(r'-\d{5}-of-\d{5}$')
QUANT_RE = re.compile(r'(?:UD-)?(?:[IT]?Q\d+(?:_[A-Z0-9]+)*|[BM]?F\d+|MXFP4(?:_MOE)?)$', re.IGNORECASE)

_pulls: dict[str, asyncio.Task] = {}


async def huggingface_search(query: str) -> list[dict]:
    if not query:
        from open_webui.routers.configs import get_catalog

        try:
            return (await get_catalog('v1/huggingface/models'))['models']
        except HTTPException as error:
            raise MachineError(f"Couldn't reach the Open WebUI catalog: {error.detail}")
    session = await get_session()
    params = {
        'filter': 'gguf',
        'sort': 'downloads',
        'direction': '-1',
        'limit': '20',
        'expand[]': ['downloads', 'likes', 'gated'],
        'search': query,
    }
    async with session.get(
        'https://huggingface.co/api/models',
        params=[
            (key, item) for key, value in params.items() for item in (value if isinstance(value, list) else [value])
        ],
        timeout=aiohttp.ClientTimeout(total=30),
    ) as response:
        response.raise_for_status()
        found = await response.json()
    return [
        {'repo': m['id'], 'downloads': m.get('downloads') or 0, 'likes': m.get('likes') or 0}
        for m in found
        if not m.get('gated') and REPO_RE.fullmatch(m['id'])
    ]


async def huggingface_variants(repo: str, stem: str = '') -> list[dict]:
    from open_webui.routers.configs import CATALOG_URL

    if not REPO_RE.fullmatch(repo) or (stem and not NAME_RE.fullmatch(stem)):
        raise MachineError('Enter a Hugging Face repository as owner/name.')
    session = await get_session()
    async with session.get(
        f'{CATALOG_URL}/v1/huggingface/models/{repo}' + (f'/quants/{stem}' if stem else ''),
        headers={'User-Agent': f'open-webui/{VERSION}'},
        timeout=aiohttp.ClientTimeout(total=30),
        trace_request_ctx={'allow_other_hosts': True},
    ) as response:
        if response.status in (401, 404):
            raise MachineError('No public repository with that name on Hugging Face.')
        response.raise_for_status()
        info = await response.json()
    if info.get('gated'):
        raise MachineError('This repository is gated, which is not supported yet.')
    files = [
        (s['rfilename'], s.get('size') or 0)
        for s in info.get('siblings', [])
        if s['rfilename'].lower().endswith('.gguf')
        and 'imatrix' not in s['rfilename'].lower()
        and PATH_RE.fullmatch(s['rfilename'])
    ]
    projectors = [f for f in files if f[0].rsplit('/', 1)[-1].lower().startswith('mmproj')]
    projector = min(projectors, key=lambda f: f[1], default=None)
    groups: dict[str, list[tuple[str, int]]] = {}
    for name, size in files:
        if (name, size) not in projectors:
            groups.setdefault(SHARD_RE.sub('', name.rsplit('/', 1)[-1][: -len('.gguf')]), []).append((name, size))
    variants = []
    for stem, parts in groups.items():
        match = QUANT_RE.search(stem)
        variants.append(
            {
                'stem': stem,
                'name': match[0] if match else stem,
                'files': [name for name, _ in sorted(parts)] + ([projector[0]] if projector else []),
                'size': sum(size for _, size in parts) + (projector[1] if projector else 0),
                'vision': projector is not None,
            }
        )
    return sorted(variants, key=lambda v: v['size'])


async def emit_pull(admin_id: str, runtime_id: str, step: str, **extra):
    from open_webui.socket.main import emit_to_users

    await emit_to_users(
        'events', {'data': {'type': 'runtimes:pull', 'id': runtime_id, 'step': step, **extra}}, [admin_id]
    )


async def pull(request, runtime_id: str, repo: str, stem: str, admin_id: str):
    from open_webui.routers import openai

    emit = partial(emit_pull, admin_id, runtime_id)
    try:
        runtime = await get_runtime(runtime_id)
        if not NAME_RE.fullmatch(stem):
            raise MachineError('That quant is not in the repository.')
        variant = next((v for v in await huggingface_variants(repo, stem) if v['stem'] == stem), None)
        if variant is None:
            raise MachineError('That quant is not in the repository.')
        settings = {
            'ROOT': runtime['root'],
            'MODELS': models_dir(runtime),
            'PORT': str(runtime['port']),
            'REPO': repo,
            'STEM': stem,
            'FILES': ' '.join(variant['files']),
            'SINGLE': '1' if len(variant['files']) == 1 else '',
        }
        script = ''.join(f'{name}={shlex.quote(value)}\n' for name, value in settings.items()) + PULL
        error, done, tail = None, False, []
        async with await managed.open_host(runtime) as host:
            proc = await host.start(script)
            try:
                async for line in proc.lines():
                    line = line.rstrip('\n')
                    tail = [*tail[-19:], line]
                    if line.startswith('OPEN_WEBUI:progress:'):
                        await emit('progress', stem=stem, bytes=int(line.split(':', 2)[2]), total=variant['size'])
                    elif line.startswith('OPEN_WEBUI:error:'):
                        error = line.split(':', 2)[2]
                    elif line == 'OPEN_WEBUI:done':
                        done = True
                await proc.wait()
            finally:
                proc.close()
        if not done:
            raise MachineError(error or '\n'.join(tail[-5:]) or 'Download stopped.')
        await openai.clear_models_cache(request)
        await emit('done')
    except Exception as error:
        log.warning('Pulling %s %s onto runtime %s failed: %s', repo, stem, runtime_id, describe(error))
        await emit('error', message=describe(error))
    finally:
        _pulls.pop(runtime_id, None)


def start_pull(request, runtime_id: str, repo: str, stem: str, admin_id: str):
    if runtime_id in _pulls:
        raise MachineError('A model is already downloading to this runtime.')
    _pulls[runtime_id] = asyncio.create_task(pull(request, runtime_id, repo, stem, admin_id))


async def cancel_pull(runtime_id: str):
    runtime = await get_runtime(runtime_id)
    pid = shlex.quote(runtime['root'] + '/pull.pid')
    async with await managed.open_host(runtime) as host:
        await host.sh(f'[ -f {pid} ] && kill $(cat {pid}) 2>/dev/null; rm -f {pid}; true\n')


async def list_models(runtime_id: str) -> list[dict]:
    runtime = await get_runtime(runtime_id)
    models = shlex.quote(models_dir(runtime))
    async with await managed.open_host(runtime) as host:
        output = await host.sh(f'cd {models} 2>/dev/null && for f in *; do [ -e "$f" ] && du -sk "$f"; done; true\n')
    rows = (line.split('\t', 1) for line in output.splitlines() if '\t' in line)
    return [{'name': name, 'size': int(kib) * 1024} for kib, name in rows]


GGUF_SCALARS = {0: '<B', 1: '<b', 2: '<H', 3: '<h', 4: '<I', 5: '<i', 6: '<f', 7: '<?', 10: '<Q', 11: '<q', 12: '<d'}


class _Stream:
    def __init__(self, lines):
        self.lines = lines
        self.text = ''
        self.data = bytearray()

    async def read(self, size: int) -> bytes:
        while len(self.data) < size:
            line = await anext(self.lines, None)
            if line is None:
                raise MachineError('Not a GGUF file.')
            self.text += line.strip()
            whole = len(self.text) - len(self.text) % 4
            self.data += base64.b64decode(self.text[:whole])
            self.text = self.text[whole:]
        chunk = bytes(self.data[:size])
        del self.data[:size]
        return chunk


async def _gguf_metadata(stream: _Stream) -> dict:

    async def unpack(fmt: str):
        return struct.unpack(fmt, await stream.read(struct.calcsize(fmt)))[0]

    async def string() -> str:
        return (await stream.read(await unpack('<Q'))).decode(errors='replace')

    async def value(kind: int, keep: bool):
        if kind == 8:
            return await string()
        if kind != 9:
            return await unpack(GGUF_SCALARS[kind])
        item, count = await unpack('<I'), await unpack('<Q')
        if not keep and item in GGUF_SCALARS:
            await stream.read(count * struct.calcsize(GGUF_SCALARS[item]))
            return {'count': count}
        items = [await value(item, keep) for _ in range(count)]
        return items if keep else {'count': count}

    if await stream.read(4) != b'GGUF':
        raise MachineError('Not a GGUF file.')
    version, tensors, count = await unpack('<I'), await unpack('<Q'), await unpack('<Q')
    metadata = {}
    for _ in range(count):
        key = await string()
        metadata[key] = await value(await unpack('<I'), not key.startswith('tokenizer.ggml.'))
    return {'version': version, 'tensor_count': tensors, 'metadata': metadata}


async def model_info(runtime_id: str, name: str) -> list[dict]:
    runtime = await get_runtime(runtime_id)
    if not NAME_RE.fullmatch(name) or name not in {m['name'] for m in await list_models(runtime_id)}:
        raise MachineError('Unknown model.')
    path = f'{models_dir(runtime)}/{name}'
    async with await managed.open_host(runtime) as host:
        listing = await host.sh(f'[ -d {shlex.quote(path)} ] && ls {shlex.quote(path)}; true\n')
        files = [f'{name}/{f}' for f in listing.split()] if listing.strip() else [name]
        found = []
        for file in files:
            if not file.endswith('.gguf') or re.search(r'-\d{5}-of-\d{5}\.gguf$', file) and '-00001-of-' not in file:
                continue
            proc = await host.start(
                f'base64 < {shlex.quote(models_dir(runtime) + "/" + file)} 2>/dev/null | fold -w 76\n'
            )
            try:
                found.append({'file': file.rsplit('/', 1)[-1], **await _gguf_metadata(_Stream(proc.lines()))})
            finally:
                proc.close()
    return sorted(found, key=lambda entry: entry['metadata'].get('general.type') == 'mmproj')


async def delete_model(request, runtime_id: str, name: str):
    from open_webui.routers import openai

    if not NAME_RE.fullmatch(name):
        raise MachineError('Unknown model.')
    runtime = await get_runtime(runtime_id)
    path = shlex.quote(f'{models_dir(runtime)}/{name}')
    reload = shlex.quote(f'http://127.0.0.1:{runtime["port"]}/models?reload=1')
    async with await managed.open_host(runtime) as host:
        await host.sh(f'rm -rf {path}\ncurl -s -o /dev/null {reload} || true\n')
    await openai.clear_models_cache(request)


async def _copy(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        with suppress(Exception):
            writer.write_eof()


class Reach:
    def __init__(self):
        self.listeners: dict[str, int] = {}
        self.servers: dict[str, asyncio.Server] = {}
        self.conns: dict[str, asyncssh.SSHClientConnection] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    async def port_for(self, host: str) -> int:
        runtime = await get_runtime(host.removesuffix(RUNTIME_HOST_SUFFIX).replace('-', '_'))
        if not runtime.get('root'):
            raise MachineError('This runtime is not installed yet.')
        start = f'{shlex.quote(runtime["root"] + "/start.sh")}\n'
        if runtime.get('local') is not None:
            await local.LocalHost().sh(start)
            return runtime['port']
        async with self.locks.setdefault(runtime['id'], asyncio.Lock()):
            if runtime['id'] not in self.listeners:
                server = await asyncio.start_server(partial(self._pipe, runtime['id']), '127.0.0.1', 0)
                self.servers[runtime['id']] = server
                self.listeners[runtime['id']] = server.sockets[0].getsockname()[1]
            return self.listeners[runtime['id']]

    async def _conn(self, runtime: dict):
        async with self.locks.setdefault(runtime['id'], asyncio.Lock()):
            conn = self.conns.get(runtime['id'])
            if conn is None or conn.is_closed():
                conn = await ssh.connect(runtime['ssh'], key=await ssh.machine_key(runtime['id']))
                await ssh.sh(conn, f'{shlex.quote(runtime["root"] + "/start.sh")}\n')
                self.conns[runtime['id']] = conn
            return conn

    async def _pipe(self, runtime_id: str, reader, writer):
        try:
            runtime = await get_runtime(runtime_id)
            conn = await self._conn(runtime)
            try:
                upstream = await conn.open_connection('127.0.0.1', runtime['port'])
            except asyncssh.ChannelOpenError:
                await ssh.sh(conn, f'{shlex.quote(runtime["root"] + "/start.sh")}\n')
                upstream = await conn.open_connection('127.0.0.1', runtime['port'])
        except Exception as error:
            log.warning('Runtime %s is unreachable: %s', runtime_id, describe(error))
            writer.close()
            return
        try:
            await asyncio.gather(_copy(reader, upstream[1]), _copy(upstream[0], writer), return_exceptions=True)
        finally:
            upstream[1].close()
            writer.close()

    async def disconnect(self, runtime_id: str):
        conn = self.conns.pop(runtime_id, None)
        if conn:
            conn.close()

    async def drop(self, runtime_id: str):
        await self.disconnect(runtime_id)
        server = self.servers.pop(runtime_id, None)
        self.listeners.pop(runtime_id, None)
        if server:
            server.close()


reach = Reach()
