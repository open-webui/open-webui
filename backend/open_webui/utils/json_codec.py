"""The app-wide JSON codec, selected by the ``ENABLE_JITER`` env var.

Every module that would otherwise reach for stdlib ``json`` imports ``JSONCodec``
from here, so the whole app switches parser from a single flag. With the flag off
these are stdlib ``json`` and engineio's codec verbatim. With it on, ``loads`` parses
with jiter, which matches stdlib's output (big ints, ``NaN``/``Infinity``, last
duplicate key wins); anything jiter rejects, and any call with extra arguments, goes
to stdlib, so errors are stdlib's ``JSONDecodeError``. ``dumps`` is stdlib either way.
``dumps_bytes`` returns UTF-8 bytes for sinks that re-parse the payload.
"""

from __future__ import annotations

import json as stdlib_json
import math

from engineio import json as engineio_json
from open_webui.env import ENABLE_JITER


def _parse_finite(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError(f'Out of range float values are not JSON compliant: {value}')
    return parsed


class _StrictSocketIOJSON:
    JSONDecodeError = stdlib_json.JSONDecodeError
    dumps = staticmethod(engineio_json.dumps)

    @staticmethod
    def loads(s, *args, **kwargs):
        kwargs['parse_constant'] = _parse_finite
        kwargs['parse_float'] = _parse_finite
        return engineio_json.loads(s, *args, **kwargs)


if ENABLE_JITER:
    import jiter

    class JiterCodec:
        """stdlib-``json``-compatible codec that parses with jiter."""

        JSONDecodeError = stdlib_json.JSONDecodeError
        dumps = staticmethod(stdlib_json.dumps)

        @staticmethod
        def loads(s, *args, **kwargs):
            if args or kwargs:
                return stdlib_json.loads(s, *args, **kwargs)
            try:
                return jiter.from_json(s.encode('utf-8') if isinstance(s, str) else s)
            except (TypeError, ValueError):
                return stdlib_json.loads(s)

    # Drop-in for stdlib ``json``: ``JSONCodec.dumps`` / ``JSONCodec.loads``.
    JSONCodec = JiterCodec
else:
    JSONCodec = stdlib_json

SOCKETIO_JSON = _StrictSocketIOJSON


def dumps_bytes(obj) -> bytes:
    """JSON as UTF-8 bytes."""
    return stdlib_json.dumps(obj).encode('utf-8')
