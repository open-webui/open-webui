"""jiter-backed JSON parsing for starlette/FastAPI request bodies."""

from __future__ import annotations

from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request

from open_webui.env import ANONYMOUS_JSON_MAX_BYTES
from open_webui.utils.auth import bearer_security, get_current_user, get_verified_user
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import sanitize_data_for_db


def apply_jiter_request_json() -> None:
    """Parse request bodies with jiter; anything it rejects goes to stdlib ``json``,
    so a malformed body still raises the ``json.JSONDecodeError`` FastAPI turns into a 422.

    FastAPI parses a body before it checks the login, so large bodies and upload forms are checked here first.
    Also cleans the body for storage.
    """

    async def request_json(self) -> Any:
        if not hasattr(self, '_json'):
            body = await self.body()
            if len(body) > ANONYMOUS_JSON_MAX_BYTES and not getattr(self.state, 'auth_type', None):
                await get_verified_user(await get_current_user(self, None, None, await bearer_security(self)))
            self._json = sanitize_data_for_db(JSONCodec.loads(body))
        return self._json

    get_form = Request._get_form

    async def request_form(self, **kwargs: Any) -> FormData:
        if self.headers.get('Content-Type', '').lower().startswith('multipart/form-data'):
            await get_verified_user(await get_current_user(self, None, None, await bearer_security(self)))
        kwargs['max_fields'] = 20
        return await get_form(self, **kwargs)

    Request.json = request_json
    Request._get_form = request_form
