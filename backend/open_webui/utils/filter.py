import inspect
import logging
from collections.abc import Callable, Iterable
from typing import Any

from open_webui.env import ENABLE_FUNCTIONS
from open_webui.models.functions import Functions
from open_webui.utils.plugin import get_function_module_from_cache

log = logging.getLogger(__name__)


class FilterContext:
    def __init__(self):
        self.active_filters = None
        self.valves_by_id = None
        self.function_valves = {}
        self.user_valves = {}
        self.stream_handlers: dict[str, tuple[Any, tuple[str, ...], bool]] = {}

    async def get_active_filters(self):
        if self.active_filters is None:
            self.active_filters = await Functions.get_active_filter_ids()
        return self.active_filters

    async def get_function_valves(self, filter_ids, filter_id, Valves):
        if filter_id not in self.function_valves:
            if self.valves_by_id is None:
                self.valves_by_id = await Functions.get_function_valves_by_ids(filter_ids)
            valves = self.valves_by_id.get(filter_id)
            self.function_valves[filter_id] = Valves(**(valves if valves else {}))
        return self.function_valves[filter_id]

    async def get_user_valves(self, filter_id, user_id, UserValves):
        user_valves_key = (filter_id, user_id)
        if user_valves_key not in self.user_valves:
            self.user_valves[user_valves_key] = await get_user_valves(filter_id, user_id, UserValves)
        return self.user_valves[user_valves_key]

    def get_stream_handler(self, filter_id: str, handler: Callable[..., Any]) -> tuple[tuple[str, ...], bool]:
        handler_func = getattr(handler, '__func__', handler)
        cached = self.stream_handlers.get(filter_id)
        if cached is not None:
            cached_func, accepted_keys, is_coroutine = cached
            if cached_func is handler_func:
                return accepted_keys, is_coroutine

        accepted_keys = tuple(key for key in inspect.signature(handler).parameters if key != 'event')
        is_coroutine = inspect.iscoroutinefunction(handler)
        self.stream_handlers[filter_id] = (handler_func, accepted_keys, is_coroutine)
        return accepted_keys, is_coroutine


def get_filter_context(request):
    if not hasattr(request.state, 'filter_context'):
        request.state.filter_context = FilterContext()
    return request.state.filter_context


async def get_user_valves(filter_id, user_id, UserValves):
    user_valves_data = await Functions.get_user_valves_by_id_and_user_id(filter_id, user_id)
    return UserValves(**(user_valves_data if user_valves_data else {}))


async def get_function_module(request, function_id, load_from_db=True, function=None):
    """
    Get the function module by its ID.
    """
    function_module, _, _ = await get_function_module_from_cache(
        request, function_id, function=function, load_from_db=load_from_db
    )
    return function_module


def get_model_filter_ids(model, active_filters):
    filter_ids = [fid for fid, is_global in active_filters if is_global]
    if isinstance(model, dict) and 'info' in model and 'meta' in model['info']:
        filter_ids.extend(model['info']['meta'].get('filterIds', []))
        filter_ids = list(set(filter_ids))
    active_filter_ids = {fid for fid, _ in active_filters}
    return [fid for fid in filter_ids if fid in active_filter_ids]


async def resolve_filter_pipeline(request, model: dict, enabled_filter_ids: list = None):
    if not ENABLE_FUNCTIONS:
        return [], []

    active_filters = await get_filter_context(request).get_active_filters()
    filter_ids = get_model_filter_ids(model, active_filters)
    functions_by_id = {function.id: function for function in await Functions.get_functions_by_ids(filter_ids)}

    async def get_active_status(filter_id):
        function_module = await get_function_module(request, filter_id, function=functions_by_id.get(filter_id))

        if getattr(function_module, 'toggle', None):
            return filter_id in (enabled_filter_ids or set())

        return True

    # Pre-compute active status for each filter (async functions can't be used in set comprehensions)
    filter_ids = [fid for fid in filter_ids if await get_active_status(fid)]
    valves_by_id = await Functions.get_function_valves_by_ids(filter_ids)

    async def get_priority(function_id):
        try:
            function_module = await get_function_module(request, function_id, function=functions_by_id.get(function_id))
            if function_module and hasattr(function_module, 'Valves'):
                valves_db = valves_by_id.get(function_id)
                valves = function_module.Valves(**(valves_db if valves_db else {}))
                return getattr(valves, 'priority', 0)
        except Exception:
            pass
        return 0

    # Pre-compute priorities (async functions can't be used in sort keys)
    priorities = {}
    for fid in filter_ids:
        priorities[fid] = await get_priority(fid)
    filter_ids.sort(key=lambda fid: (priorities.get(fid, 0), fid))

    filter_functions = [functions_by_id[fid] for fid in filter_ids if fid in functions_by_id]
    return filter_ids, filter_functions


async def get_sorted_filter_ids(request, model: dict, enabled_filter_ids: list = None):
    filter_ids, _ = await resolve_filter_pipeline(request, model, enabled_filter_ids)

    return filter_ids


async def get_filter_functions(request, model: dict, enabled_filter_ids: list = None):
    _, filter_functions = await resolve_filter_pipeline(request, model, enabled_filter_ids)
    return filter_functions


async def apply_filter_valves(function_module, filter_context, valves_by_id, filter_ids, filter_id):
    if not (hasattr(function_module, 'valves') and hasattr(function_module, 'Valves')):
        return valves_by_id

    if filter_context is not None:
        function_module.valves = await filter_context.get_function_valves(filter_ids, filter_id, function_module.Valves)
        return valves_by_id

    if valves_by_id is None:
        valves_by_id = await Functions.get_function_valves_by_ids(filter_ids)
    valves = valves_by_id.get(filter_id)
    function_module.valves = function_module.Valves(**(valves if valves else {}))
    return valves_by_id


def get_filter_params(accepted_keys: Iterable[str], filter_id, filter_type, form_data, extra_params):
    param_key = 'event' if filter_type == 'stream' else 'body'
    params = {param_key: form_data}
    for key in accepted_keys:
        if key == '__id__':
            params['__id__'] = filter_id
        elif key != param_key and key in extra_params:
            params[key] = extra_params[key]
    return params


async def apply_user_valves(function_module, filter_context, filter_id, params):
    if '__user__' not in params or not hasattr(function_module, 'UserValves'):
        return

    user_id = params['__user__'].get('id')
    if filter_context is not None:
        user_valves = await filter_context.get_user_valves(filter_id, user_id, function_module.UserValves)
    else:
        user_valves = await get_user_valves(filter_id, user_id, function_module.UserValves)
    params['__user__']['valves'] = user_valves


async def process_filter_function(
    request,
    function,
    filter_type,
    form_data,
    extra_params,
    filter_context,
    valves_by_id,
    filter_ids,
):
    filter_id = function.id

    function_module = await get_function_module(
        request, filter_id, load_from_db=(filter_type != 'stream'), function=function
    )
    handler = getattr(function_module, filter_type, None)
    if not callable(handler):
        return form_data, valves_by_id, None

    skip_files = (
        function_module.file_handler if filter_type == 'inlet' and hasattr(function_module, 'file_handler') else None
    )

    try:
        valves_by_id = await apply_filter_valves(function_module, filter_context, valves_by_id, filter_ids, filter_id)
        if filter_type == 'stream' and filter_context is not None:
            accepted_keys, is_coroutine = filter_context.get_stream_handler(filter_id, handler)
        else:
            accepted_keys = inspect.signature(handler).parameters
            is_coroutine = inspect.iscoroutinefunction(handler)
        params = get_filter_params(accepted_keys, filter_id, filter_type, form_data, extra_params)

        if '__user__' in accepted_keys:
            try:
                await apply_user_valves(function_module, filter_context, filter_id, params)
            except Exception:
                log.exception('Failed to get user valves for filter %s', filter_id)

        form_data = await handler(**params) if is_coroutine else handler(**params)
    except Exception:
        if filter_type == 'inlet':
            log.debug('Error in inlet filter %s', filter_id, exc_info=True)
        else:
            log.exception('Error in %s filter %s', filter_type, filter_id)
        raise

    return form_data, valves_by_id, skip_files


# Let these filters pass what helps and catch what harms,
# and spare us the bug report that explains the difference.
async def process_filter_functions(
    request,
    filter_context,
    filter_functions,
    filter_type,
    form_data,
    extra_params,
):
    # The router's selection event belongs to the UI, outside the provider's token stream.
    if filter_type == 'stream' and isinstance(form_data, dict) and 'selected_model_id' in form_data:
        return form_data, {}

    if not ENABLE_FUNCTIONS:
        return form_data, {}

    skip_files = None
    valves_by_id = None
    filter_ids = [function.id for function in filter_functions if function]

    for function in filter_functions:
        if not function:
            continue

        form_data, valves_by_id, file_handler = await process_filter_function(
            request,
            function,
            filter_type,
            form_data,
            extra_params,
            filter_context,
            valves_by_id,
            filter_ids,
        )
        skip_files = skip_files or file_handler

    # Handle file cleanup for inlet
    if skip_files:
        if 'files' in form_data.get('metadata', {}):
            del form_data['metadata']['files']
        if 'files' in form_data:
            del form_data['files']

    return form_data, {}
