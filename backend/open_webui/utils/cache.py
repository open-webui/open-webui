import functools
import math
import time
from collections.abc import Callable, Hashable
from types import SimpleNamespace


def cached(ttl: float | None = None, *, key_builder: Callable[..., Hashable]):
    """Cache an async function's non-None results in process memory for ttl seconds, or forever when ttl is unset."""

    def decorator(func):
        # Every entry shares one ttl, so insertion order is expiry order.
        entries: dict[Hashable, tuple[float, object]] = {}

        async def clear():
            # A pending request may complete after this invalidation.
            nonlocal entries
            entries = {}

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            key = key_builder(func, *args, **kwargs)
            now = time.monotonic()
            expires_at, value = entries.get(key, (0.0, None))
            if now < expires_at:
                return value

            generation = entries
            result = await func(*args, **kwargs)
            if result is not None and generation is entries:
                now = time.monotonic()
                while entries and next(iter(entries.values()))[0] <= now:
                    del entries[next(iter(entries))]
                entries.pop(key, None)
                entries[key] = (now + ttl if ttl else math.inf, result)
            return result

        wrapper.cache = SimpleNamespace(clear=clear)
        return wrapper

    return decorator
