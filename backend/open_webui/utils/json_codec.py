"""The app-wide JSON codec, selected by the ``ENABLE_JITER`` env var.

Every module that would otherwise reach for stdlib ``json`` imports ``JSONCodec``
from here, so the whole app switches parser from a single flag. With the flag off
these are stdlib ``json`` and engineio's codec verbatim. With it on, ``loads`` parses
with jiter, which matches stdlib's output (big ints, ``NaN``/``Infinity``, last
duplicate key wins); anything jiter rejects, and any call with extra arguments, goes
to stdlib, so errors are stdlib's ``JSONDecodeError``. ``dumps`` is stdlib either way.
``dumps_bytes`` returns compact UTF-8 bytes for sinks that re-parse the payload.
"""

from __future__ import annotations

import json as stdlib_json

from engineio import json as engineio_json
from open_webui.env import ENABLE_JITER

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
    # Codec handed to the socket.io/engineio managers, which default to their own.
    SOCKETIO_JSON = JiterCodec
else:
    JSONCodec = stdlib_json
    SOCKETIO_JSON = engineio_json

_COMPACT_ENCODER = stdlib_json.JSONEncoder(ensure_ascii=False, separators=(',', ':'))


def dumps_bytes(obj) -> bytes:
    """Compact JSON as UTF-8 bytes."""
    try:
        return _COMPACT_ENCODER.encode(obj).encode('utf-8')
    except UnicodeEncodeError:
        # Surrogates cannot be encoded as UTF-8.
        return stdlib_json.dumps(obj, separators=(',', ':')).encode('utf-8')
