"""The app-wide JSON codec, selected by the ``ENABLE_MSGSPEC`` env var.

Every module that would otherwise reach for stdlib ``json`` imports ``JSONCodec``
from here, so the whole app switches implementation from a single flag. With the
flag off these are stdlib ``json`` and engineio's codec verbatim. ``dumps_bytes``
returns UTF-8 bytes for sinks that re-parse the payload.
"""

from __future__ import annotations

import json as stdlib_json
from typing import Any

from engineio import json as engineio_json
from open_webui.env import ENABLE_MSGSPEC

if ENABLE_MSGSPEC:
    import msgspec

    FAST_PATH_KWARGS = ({'separators': (',', ':')}, {'ensure_ascii': False})

    class MsgspecCodec:
        """stdlib-``json``-compatible codec backed by msgspec."""

        JSONDecodeError = stdlib_json.JSONDecodeError

        @staticmethod
        def dumps(obj: Any, *args: Any, **kwargs: Any) -> str:
            if args or (kwargs and kwargs not in FAST_PATH_KWARGS):
                return stdlib_json.dumps(obj, *args, **kwargs)
            try:
                serialized = msgspec.json.encode(obj).decode('utf-8')
            except (TypeError, ValueError, RecursionError):
                return stdlib_json.dumps(obj, *args, **kwargs)
            # Raw, these three split an SSE frame reassembled with ``splitlines()``.
            if '\u2028' in serialized or '\u2029' in serialized or '\x85' in serialized:
                return serialized.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029').replace('\x85', '\\u0085')
            return serialized

        @staticmethod
        def loads(s: Any, *args: Any, **kwargs: Any) -> Any:
            if args or kwargs:
                return stdlib_json.loads(s, *args, **kwargs)
            try:
                return msgspec.json.decode(s)
            except (TypeError, ValueError):
                return stdlib_json.loads(s)

    # Drop-in for stdlib ``json``: ``JSONCodec.dumps`` / ``JSONCodec.loads``.
    JSONCodec = MsgspecCodec
    # Codec handed to the socket.io/engineio managers, which default to their own.
    SOCKETIO_JSON = MsgspecCodec

    def dumps_bytes(obj: Any) -> bytes:
        """JSON as UTF-8 bytes."""
        try:
            return msgspec.json.encode(obj)
        except (TypeError, ValueError, RecursionError):
            return stdlib_json.dumps(obj).encode('utf-8')
else:
    JSONCodec = stdlib_json
    SOCKETIO_JSON = engineio_json

    def dumps_bytes(obj: Any) -> bytes:
        """JSON as UTF-8 bytes."""
        return stdlib_json.dumps(obj).encode('utf-8')
