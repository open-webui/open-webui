"""msgspec-backed JSON parsing and rendering for starlette/FastAPI requests and responses."""

from __future__ import annotations

import json
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from open_webui.env import ENABLE_MSGSPEC
from open_webui.utils.json_codec import JSONCodec


def apply_msgspec_http_json() -> None:
    """Parse request bodies and serialize ``JSONResponse`` with msgspec."""
    if not ENABLE_MSGSPEC:
        return

    import msgspec

    def render(self, content: Any) -> bytes:
        try:
            return msgspec.json.encode(content)
        except (TypeError, ValueError, RecursionError):
            return json.dumps(
                content,
                ensure_ascii=False,
                allow_nan=False,
                indent=None,
                separators=(',', ':'),
            ).encode('utf-8')

    async def request_json(self) -> Any:
        if not hasattr(self, '_json'):
            self._json = JSONCodec.loads(await self.body())
        return self._json

    JSONResponse.render = render
    Request.json = request_json
