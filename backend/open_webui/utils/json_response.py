"""jiter-backed JSON parsing for starlette/FastAPI request bodies."""

from __future__ import annotations

from typing import Any

from starlette.requests import Request

from open_webui.env import ENABLE_JITER
from open_webui.utils.json_codec import JSONCodec


def apply_jiter_request_json() -> None:
    """Parse request bodies with jiter; anything it rejects goes to stdlib ``json``,
    so a malformed body still raises the ``json.JSONDecodeError`` FastAPI turns into a 422.

    A no-op unless ``ENABLE_JITER`` is set, leaving starlette's own implementation untouched.
    """
    if not ENABLE_JITER:
        return

    async def request_json(self) -> Any:
        if not hasattr(self, '_json'):
            self._json = JSONCodec.loads(await self.body())
        return self._json

    Request.json = request_json
