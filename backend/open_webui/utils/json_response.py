"""jiter-backed JSON parsing for starlette/FastAPI request bodies."""

from __future__ import annotations

from typing import Any

from starlette.requests import Request

from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import sanitize_data_for_db


def apply_jiter_request_json() -> None:
    """Parse request bodies with jiter; anything it rejects goes to stdlib ``json``,
    so a malformed body still raises the ``json.JSONDecodeError`` FastAPI turns into a 422.

    Also cleans the body for storage, so it applies with ``ENABLE_JITER`` off too.
    """

    async def request_json(self) -> Any:
        if not hasattr(self, '_json'):
            self._json = sanitize_data_for_db(JSONCodec.loads(await self.body()))
        return self._json

    Request.json = request_json
