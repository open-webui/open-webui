import asyncio
import copy
import logging
import sys

from fastapi import Request
from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL
from open_webui.env import (
    BYPASS_MODEL_ACCESS_CONTROL,
    ENABLE_FUNCTIONS,
    GLOBAL_LOG_LEVEL,
    REDIS_KEY_PREFIX,
    WEBSOCKET_MANAGER,
)
from open_webui.events import EVENTS, publish_event
from open_webui.functions import get_function_models
from open_webui.models.access_grants import AccessGrants
from open_webui.models.config import Config
from open_webui.models.functions import Functions
from open_webui.models.groups import Groups
from open_webui.models.models import Models
from open_webui.models.users import UserModel
from open_webui.routers import ollama, openai
from open_webui.socket.utils import RedisDict
from open_webui.utils.access_control import has_base_model_access
from open_webui.utils.chat_variables import get_chat_variables_schema
from open_webui.utils.cluster import notify_cluster_change
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.plugin import (
    get_function_module_from_cache,
    get_functions_cache,
)
from open_webui.utils.router_models import LEGACY_CONFIG_KEYS, heal_router_models

logging.basicConfig(stream=sys.stdout, level=GLOBAL_LOG_LEVEL)
log = logging.getLogger(__name__)

BASE_MODELS_CACHE_KEY = f'{REDIS_KEY_PREFIX}:models:base'


def base_models_cache_key(app) -> str:
    revision = getattr(getattr(app.state, 'cluster_state', None), 'base_revision', 0)
    return f'{BASE_MODELS_CACHE_KEY}:v{revision}' if revision else BASE_MODELS_CACHE_KEY


def public_model_params(params):
    controls = params.get('model_controls', {})
    public = (
        {
            'model_controls': {
                key: {
                    **{
                        field: control[field]
                        for field in ('label', 'description', 'default', 'display')
                        if field in control
                    },
                    'options': {key: {'label': option['label']} for key, option in control['options'].items()},
                }
                for key, control in controls.items()
            }
        }
        if controls
        else {}
    )
    for key in ('compact_token_threshold', 'function_calling'):
        if key in params:
            public[key] = params[key]
    return public


async def fetch_ollama_models(request: Request, user: UserModel = None):
    raw_ollama_models = await ollama.get_all_models(request, user=user)
    return [
        {
            'id': model['model'],
            'name': model['name'],
            'object': 'model',
            'created': 0,
            'owned_by': 'ollama',
            'ollama': model,
            'loaded': 'expires_at' in model,
            'connection_type': model.get('connection_type', 'local'),
            'tags': model.get('tags', []),
        }
        for model in raw_ollama_models['models']
    ]


async def fetch_openai_models(request: Request, user: UserModel = None):
    openai_response = await openai.get_all_models(request, user=user)
    return openai_response['data']


async def get_all_base_models(request: Request, user: UserModel = None):
    config = await Config.get_many('openai.enable', 'ollama.enable')
    openai_task = fetch_openai_models(request, user) if config.get('openai.enable') else asyncio.sleep(0, result=[])
    ollama_task = fetch_ollama_models(request, user) if config.get('ollama.enable') else asyncio.sleep(0, result=[])
    function_task = get_function_models(request)

    openai_models, ollama_models, function_models = await asyncio.gather(openai_task, ollama_task, function_task)

    return function_models + openai_models + ollama_models


async def publish_model_availability_events(request: Request, base_models: list[dict]):
    available_models = {model['id']: model.get('name') for model in base_models}
    previous_models = request.app.state.BASE_MODELS_SNAPSHOT
    request.app.state.BASE_MODELS_SNAPSHOT = available_models
    if previous_models is None:
        return

    for model_id in sorted(available_models.keys() - previous_models.keys()):
        await publish_event(
            request,
            EVENTS.MODEL_AVAILABLE,
            subject_id=model_id,
            subject_type='model',
            source='system',
            data={'name': available_models[model_id]},
        )
    for model_id in sorted(previous_models.keys() - available_models.keys()):
        await publish_event(
            request,
            EVENTS.MODEL_UNAVAILABLE,
            subject_id=model_id,
            subject_type='model',
            source='system',
            data={'name': previous_models[model_id]},
        )


async def get_all_models(request, refresh: bool = False, user: UserModel = None):
    while True:
        generation = getattr(request.app.state, 'model_cache_generation', 0)
        models = await _build_models(request, refresh, user, generation)
        if generation == getattr(request.app.state, 'model_cache_generation', 0):
            return models


async def _build_models(request, refresh, user, generation):
    base_key = base_models_cache_key(request.app)
    config = await Config.get_many(
        'models.base_models_cache',
        'router.models',
        'models.default_metadata',
        'models.default_params',
        *LEGACY_CONFIG_KEYS,
    )
    if refresh:
        await openai.get_all_models.cache.clear()
        await ollama.get_all_models.cache.clear()
        redis = getattr(request.app.state, 'redis', None)
        if redis is not None:
            await redis.delete(base_key)
        request.app.state.BASE_MODELS = []

    redis = getattr(request.app.state, 'redis', None)
    use_cache = (
        config.get('models.base_models_cache')
        and not refresh
        and not getattr(request.app.state, 'bypass_base_models_cache', False)
    )
    base_models = None

    if use_cache and redis is not None:
        cached_base_models = await redis.get(base_key)
        if cached_base_models:
            base_models = JSONCodec.loads(cached_base_models)
            if generation != getattr(request.app.state, 'model_cache_generation', 0):
                return []
            request.app.state.BASE_MODELS = base_models
        else:
            await openai.get_all_models.cache.clear()
            await ollama.get_all_models.cache.clear()
    elif use_cache and request.app.state.MODELS and request.app.state.BASE_MODELS:
        base_models = request.app.state.BASE_MODELS

    if base_models is None:
        base_models = await get_all_base_models(request, user=user)
        if generation != getattr(request.app.state, 'model_cache_generation', 0):
            return []
        await publish_model_availability_events(request, base_models)
        if base_models:
            if generation != getattr(request.app.state, 'model_cache_generation', 0):
                return []
            request.app.state.BASE_MODELS = base_models
            if config.get('models.base_models_cache') and redis is not None:
                await redis.set(base_key, JSONCodec.dumps(base_models), ex=86400)
        else:
            if redis is not None and getattr(request.app.state, 'bypass_base_models_cache', False):
                await redis.delete(base_key)
            base_models = request.app.state.BASE_MODELS

    if generation != getattr(request.app.state, 'model_cache_generation', 0):
        return []
    request.app.state.bypass_base_models_cache = False
    # Copy before merging presets into the provider data.
    models = [model.copy() for model in base_models]

    # If there are no models, return an empty list
    if not models:
        if isinstance(request.app.state.MODELS, RedisDict):
            request.app.state.MODELS.set({})
        else:
            request.app.state.MODELS = {}
        return []

    config['router.models'] = await heal_router_models(models, config)

    # Add router models
    models = models + [
        {
            'id': model['id'],
            'name': model['name'],
            'info': {
                'meta': model['meta'],
            },
            'object': 'model',
            'created': 0,
            'owned_by': 'router',
            'router': True,
        }
        for model in config.get('router.models') or []
    ]

    # One query per type: the global sets are subsets of the active sets, so
    # deriving them from the same rows halves the function-table queries.
    if ENABLE_FUNCTIONS:
        active_actions = await Functions.get_active_function_ids_by_type('action')
        global_action_ids = {function_id for function_id, is_global in active_actions if is_global}
        enabled_action_ids = {function_id for function_id, _ in active_actions}

        active_filters = await Functions.get_active_function_ids_by_type('filter')
        global_filter_ids = {function_id for function_id, is_global in active_filters if is_global}
        enabled_filter_ids = {function_id for function_id, _ in active_filters}
    else:
        global_action_ids = set()
        enabled_action_ids = set()
        global_filter_ids = set()
        enabled_filter_ids = set()

    custom_models = await Models.get_all_models()

    # Single O(1) lookup: Ollama base names first, then exact IDs (exact wins).
    base_model_lookup = {}
    for model in models:
        if model.get('owned_by') == 'ollama':
            base_model_lookup.setdefault(model['id'].split(':')[0], model)
        base_model_lookup[model['id']] = model

    existing_ids = {m['id'] for m in models}
    inactive_ids = set()

    for custom_model in custom_models:
        if custom_model.base_model_id is None:
            # Override applied directly to a base model (shares the same ID)
            model = base_model_lookup.get(custom_model.id)

            if model:
                if custom_model.is_active:
                    router_meta = model['info']['meta'] if model.get('router') else None
                    if not router_meta:
                        model['name'] = custom_model.name
                    model['info'] = custom_model.model_dump(exclude={'meta': {'profile_image_url'}})
                    if router_meta:
                        # Router settings own name, details and routes; the row adds access, visibility and the rest
                        model['info']['meta'].update(router_meta)
                    schema = get_chat_variables_schema(custom_model.params.model_dump().get('system'))
                    if schema:
                        model['info'].setdefault('meta', {})['chat_variables_schema'] = schema
                    elif isinstance(model['info'].get('meta'), dict):
                        model['info']['meta'].pop('chat_variables_schema', None)

                    action_ids = []
                    filter_ids = []

                    if 'info' in model:
                        if 'meta' in model['info']:
                            if ENABLE_FUNCTIONS:
                                action_ids.extend(model['info']['meta'].get('actionIds', []))
                                filter_ids.extend(model['info']['meta'].get('filterIds', []))

                        model['info']['params'] = public_model_params(model['info'].get('params', {}))

                    model['action_ids'] = action_ids
                    model['filter_ids'] = filter_ids
                else:
                    inactive_ids.add(id(model))

        elif custom_model.is_active:
            if custom_model.id in existing_ids:
                continue

            owned_by = 'openai'
            connection_type = None
            pipe = None

            base_model = base_model_lookup.get(custom_model.base_model_id)
            if base_model is None:
                base_model = base_model_lookup.get(custom_model.base_model_id.split(':')[0])
            if base_model:
                owned_by = base_model.get('owned_by', 'unknown')
                if 'pipe' in base_model:
                    pipe = base_model['pipe']
                connection_type = base_model.get('connection_type', None)

            model = {
                'id': f'{custom_model.id}',
                'name': custom_model.name,
                'object': 'model',
                'created': custom_model.created_at,
                'owned_by': owned_by,
                'connection_type': connection_type,
                'preset': True,
                **({'pipe': pipe} if pipe is not None else {}),
                **({'provider': base_model.get('provider')} if base_model and base_model.get('provider') else {}),
                **({'loaded': base_model.get('loaded')} if base_model and base_model.get('loaded') is not None else {}),
            }

            info = custom_model.model_dump(exclude={'meta': {'profile_image_url'}})
            schema = get_chat_variables_schema(custom_model.params.model_dump().get('system'))
            if schema:
                info.setdefault('meta', {})['chat_variables_schema'] = schema
            elif isinstance(info.get('meta'), dict):
                info['meta'].pop('chat_variables_schema', None)
            info['params'] = public_model_params(info.get('params', {}))

            model['info'] = info

            action_ids = []
            filter_ids = []

            if custom_model.meta:
                meta = custom_model.meta.model_dump()

                if ENABLE_FUNCTIONS and 'actionIds' in meta:
                    action_ids.extend(meta['actionIds'])

                if ENABLE_FUNCTIONS and 'filterIds' in meta:
                    filter_ids.extend(meta['filterIds'])

            model['action_ids'] = action_ids
            model['filter_ids'] = filter_ids

            models.append(model)

    models = [model for model in models if id(model) not in inactive_ids]

    # Process action_ids to get the actions
    def get_action_items_from_module(function, module):
        actions = []
        if hasattr(module, 'actions'):
            actions = module.actions
            return [
                {
                    'id': f'{function.id}.{action["id"]}',
                    'name': action.get('name', f'{function.name} ({action["id"]})'),
                    'description': function.meta.description,
                    'icon': action.get(
                        'icon_url',
                        function.meta.manifest.get('icon_url', None)
                        or getattr(module, 'icon_url', None)
                        or getattr(module, 'icon', None),
                    ),
                }
                for action in actions
            ]
        else:
            return [
                {
                    'id': function.id,
                    'name': function.name,
                    'description': function.meta.description,
                    'icon': function.meta.manifest.get('icon_url', None)
                    or getattr(module, 'icon_url', None)
                    or getattr(module, 'icon', None),
                }
            ]

    # Process filter_ids to get the filters
    def get_filter_items_from_module(function, module):
        return [
            {
                'id': function.id,
                'name': function.name,
                'description': function.meta.description,
                'icon': function.meta.manifest.get('icon_url', None)
                or getattr(module, 'icon_url', None)
                or getattr(module, 'icon', None),
                'has_user_valves': hasattr(module, 'UserValves'),
            }
        ]

    # Batch-prefetch all needed function records to avoid N+1 queries
    all_function_ids = set()
    for model in models:
        all_function_ids.update(model.get('action_ids', []))
        all_function_ids.update(model.get('filter_ids', []))
    all_function_ids.update(global_action_ids)
    all_function_ids.update(global_filter_ids)

    functions_by_id = {f.id: f for f in await Functions.get_functions_by_ids(list(all_function_ids))}

    # Warm each installed function once, avoiding per-model freshness checks and errors for missing functions.
    for function_id, function in functions_by_id.items():
        try:
            await get_function_module_from_cache(request, function_id, function=function)
        except Exception as e:
            log.debug('Failed to load function module for %s: %s', function_id, e)

    # Apply global model defaults to all models
    # Per-model overrides take precedence over global defaults
    default_metadata = config.get('models.default_metadata') or {}

    if default_metadata:
        for model in models:
            info = model.get('info')

            if info is None:
                model['info'] = {'meta': copy.deepcopy(default_metadata)}
                continue

            meta = info.setdefault('meta', {})
            for key, value in default_metadata.items():
                if key == 'capabilities':
                    # Merge capabilities: defaults as base, per-model overrides win
                    existing = meta.get('capabilities') or {}
                    meta['capabilities'] = {**value, **existing}
                elif meta.get(key) is None:
                    meta[key] = copy.deepcopy(value)

    # Batch-fetch all function valves in one query to avoid N+1 DB hits
    # inside get_action_priority (previously called per action × per model).
    all_function_valves = await Functions.get_function_valves_by_ids(list(all_function_ids))
    functions_cache = get_functions_cache(request)

    # Global actions and filters appear in every model, so priorities and item
    # lists are memoized across the loop instead of rebuilt per model.
    action_priorities = {}

    def get_action_priority(action_id):
        if action_id in action_priorities:
            return action_priorities[action_id]
        priority = 0
        try:
            function_module = functions_cache.get(action_id)
            if function_module and hasattr(function_module, 'Valves'):
                valves_db = all_function_valves.get(action_id)
                valves = function_module.Valves(**(valves_db if valves_db else {}))
                priority = getattr(valves, 'priority', 0)
        except Exception:
            priority = 0
        action_priorities[action_id] = priority
        return priority

    action_items_by_id = {}
    filter_items_by_id = {}
    default_params = config.get('models.default_params') or {}
    public_defaults = {
        key: default_params[key]
        for key in ('compact_token_threshold', 'function_calling')
        if default_params.get(key) is not None
    }

    for model in models:
        if public_defaults:
            info = model.get('info') or {}
            model['info'] = {
                **info,
                'params': {**public_defaults, **(info.get('params') or {})},
            }
        action_ids = [
            action_id
            for action_id in set(model.pop('action_ids', [])) | global_action_ids
            if action_id in enabled_action_ids
        ]
        action_ids.sort(key=lambda aid: (get_action_priority(aid), aid))

        filter_ids = [
            filter_id
            for filter_id in set(model.pop('filter_ids', [])) | global_filter_ids
            if filter_id in enabled_filter_ids
        ]
        # Set order varies per process, and an unstable order defeats the RedisDict content signature.
        filter_ids.sort()

        model['actions'] = []
        for action_id in action_ids:
            items = action_items_by_id.get(action_id)
            if items is None:
                action_function = functions_by_id.get(action_id)
                if action_function is None:
                    log.info('Action not found: %s', action_id)
                    action_items_by_id[action_id] = []
                    continue

                function_module = functions_cache.get(action_id)
                if function_module is None:
                    log.info('Failed to load action module: %s', action_id)
                    action_items_by_id[action_id] = []
                    continue
                items = get_action_items_from_module(action_function, function_module)
                action_items_by_id[action_id] = items
            # Shallow copies keep per-model item dicts independent, as before
            model['actions'].extend({**item} for item in items)

        model['filters'] = []
        for filter_id in filter_ids:
            items = filter_items_by_id.get(filter_id)
            if items is None:
                filter_function = functions_by_id.get(filter_id)
                if filter_function is None:
                    log.info('Filter not found: %s', filter_id)
                    filter_items_by_id[filter_id] = []
                    continue

                function_module = functions_cache.get(filter_id)
                if function_module is None:
                    log.info('Failed to load filter module: %s', filter_id)
                    filter_items_by_id[filter_id] = []
                    continue
                if getattr(function_module, 'toggle', None):
                    items = get_filter_items_from_module(filter_function, function_module)
                else:
                    items = []
                filter_items_by_id[filter_id] = items
            model['filters'].extend({**item} for item in items)

    log.debug('get_all_models() returned %s models', len(models))

    models_dict = {}
    for model in models:
        model = model.copy()
        if model.get('ollama'):
            # Keep the moving expiry in the API response, outside the registry signature.
            model['ollama'] = model['ollama'].copy()
            model['ollama'].pop('expires_at', None)
        models_dict[model['id']] = model
    if generation != getattr(request.app.state, 'model_cache_generation', 0):
        return []
    models_store = request.app.state.MODELS
    if WEBSOCKET_MANAGER == 'redis' and not isinstance(models_store, RedisDict):
        from open_webui.socket.main import MODELS

        models_store = MODELS
    if isinstance(models_store, RedisDict):
        try:
            models_store.set(models_dict)
            request.app.state.MODELS = models_store
        except Exception as e:
            log.warning(f'Failed to update Redis model cache, retaining RedisDict handle: {e}')
    else:
        request.app.state.MODELS = models_dict

    return models


async def invalidate_models_cache(
    request: Request,
    *,
    clear_base_models: bool = False,
    reason: str = 'models_updated',
) -> None:
    await notify_cluster_change(
        request.app, ['models'], reason=reason, options={'clear_base_models': clear_base_models}
    )


async def add_tether_model(request: Request, user, model_id, models=None):
    """`models` (default: the shared models), plus the user's own model `model_id` when it is one."""
    models = request.app.state.MODELS if models is None else models
    tether_model = await openai.get_tether_model(request, user, model_id)
    # dict(...items()) is one HGETALL on a Redis-backed pool.
    return {**dict(models.items()), model_id: tether_model} if tether_model else models


async def check_model_access(user, model, model_info=None, db=None):
    if model.get('owner_id') is not None and model.get('owner_id') == getattr(user, 'id', None):
        # The caller's own connection, resolved from their settings.
        return
    # Callers that already fetched the row (chat completion entry) pass it in
    if model_info is None or model_info.id != model.get('id'):
        model_info = await Models.get_model_by_id(model.get('id'), db=db)
        if model_info and model_info.base_model_id and not model.get('preset'):
            model_info = None
    if not model_info:
        if model.get('router') and user.role == 'admin':
            return
        log.warning(
            'Model access denied: user_id=%r model_id=%r reason=model_unregistered',
            user.id,
            model.get('id'),
        )
        raise Exception('Model not found')

    # One group-membership fetch shared by the direct check and every
    # base-model hop; skipped when no check below needs it.
    user_group_ids = None
    if user.id != model_info.user_id or model_info.base_model_id:
        user_group_ids = {
            group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        }

    if not (
        user.id == model_info.user_id
        or await AccessGrants.has_access(
            user_id=user.id,
            resource_type='model',
            resource_id=model_info.id,
            permission='read',
            user_group_ids=user_group_ids,
            db=db,
        )
    ):
        log.warning(
            'Model access denied: user_id=%r model_id=%r reason=model_read_denied',
            user.id,
            model_info.id,
        )
        raise Exception('Model not found')

    # Enforce access on chained base models
    if not await has_base_model_access(user.id, model_info, user_role=user.role, user_group_ids=user_group_ids, db=db):
        raise Exception('Model not found')


async def get_filtered_models(models, user, db=None):
    # Filter out models that the user does not have access to
    if (
        user.role == 'user' or (user.role == 'admin' and not BYPASS_ADMIN_ACCESS_CONTROL)
    ) and not BYPASS_MODEL_ACCESS_CONTROL:
        model_infos = {}
        for model in models:
            info = model.get('info')
            # Only saved model rows carry access; injected info (router models without a row) has no id.
            if info and info.get('id'):
                model_infos[model['id']] = info

        user_group_ids = {
            group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        }

        # Batch-fetch accessible resource IDs in a single query instead of N has_access calls
        accessible_model_ids = await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='model',
            resource_ids=list(model_infos.keys()),
            permission='read',
            user_group_ids=user_group_ids,
            db=db,
        )

        filtered_models = []
        for model in models:
            model_info = model_infos.get(model['id'])
            if model_info:
                if (
                    (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL)
                    or user.id == model_info.get('user_id')
                    or model['id'] in accessible_model_ids
                ):
                    filtered_models.append(model)
            elif user.role == 'admin':
                # No DB entry means no access control configured yet;
                # only admins can see unconfigured models.
                filtered_models.append(model)

        return filtered_models
    else:
        return models
