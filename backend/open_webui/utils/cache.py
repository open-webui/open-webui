from __future__ import annotations

import functools
import time
from collections.abc import Callable, Hashable
from types import SimpleNamespace
from typing import Any


def cached(
    ttl: float | None = None,
    *,
    key_builder: Callable[..., Hashable],
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Cache an async function's non-None return values in process memory."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        entries: dict[Hashable, tuple[float, Any]] = {}

        async def clear() -> None:
            entries.clear()

        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            if ttl is not None and ttl < 0:
                return await func(*args, **kwargs)

            key = key_builder(func, *args, **kwargs)
            entry = entries.get(key)
            if entry is not None:
                expires_at, value = entry
                if time.monotonic() < expires_at:
                    return value
                entries.pop(key, None)

            result = await func(*args, **kwargs)
            if result is not None:
                if ttl:
                    now = time.monotonic()
                    while entries and now >= next(iter(entries.values()))[0]:
                        del entries[next(iter(entries))]
                    entries.pop(key, None)
                    entries[key] = (now + ttl, result)
                else:
                    entries[key] = (float('inf'), result)
            return result

        wrapper.cache = SimpleNamespace(clear=clear)
        return wrapper

    return decorator
