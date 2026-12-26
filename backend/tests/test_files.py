"""Tests for base64 image data-URI matching in open_webui.utils.files.

Tool-returned images stay inline in chat JSON when the MIME subtype contains
'+', '-', or '.' (for example image/svg+xml). See GitHub issue #37132.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

FILES_PY = Path(__file__).resolve().parents[1] / 'open_webui' / 'utils' / 'files.py'

_STUB_MODULES = (
    'aiofiles',
    'fastapi',
    'open_webui.env',
    'open_webui.models.chats',
    'open_webui.models.files',
    'open_webui.retrieval.web.utils',
    'open_webui.routers.audio',
    'open_webui.routers.files',
    'open_webui.routers.images',
    'open_webui.utils.access_control.files',
    'open_webui.storage.provider',
)

_STUB_PACKAGES = (
    'open_webui',
    'open_webui.models',
    'open_webui.retrieval',
    'open_webui.retrieval.web',
    'open_webui.routers',
    'open_webui.utils',
    'open_webui.utils.access_control',
    'open_webui.storage',
)


def _load_files_module():
    """Import utils/files.py without pulling in the rest of the application."""
    for name in _STUB_PACKAGES:
        if name not in sys.modules:
            pkg = types.ModuleType(name)
            pkg.__path__ = []
            pkg.__package__ = name
            sys.modules[name] = pkg
    for name in _STUB_MODULES:
        sys.modules.setdefault(name, MagicMock())

    spec = importlib.util.spec_from_file_location('open_webui.utils.files', FILES_PY)
    module = importlib.util.module_from_spec(spec)
    sys.modules['open_webui.utils.files'] = module
    spec.loader.exec_module(module)
    return module


files = _load_files_module()

# Minimal valid-looking payloads; matching is on the data-URI prefix only.
_B64 = 'AAAA'


def _data_uri(mime: str, payload: str = _B64) -> str:
    return f'data:{mime};base64,{payload}'


IMAGE_DATA_URIS = (
    _data_uri('image/png'),
    _data_uri('image/jpeg'),
    _data_uri('image/svg+xml'),
    _data_uri('image/x-icon'),
    _data_uri('image/x-adobe-dng'),
    _data_uri('image/vnd.microsoft.icon'),
    _data_uri('IMAGE/SVG+XML'),
    _data_uri('image/X-ICON'),
)


NON_IMAGE_DATA_URIS = (
    _data_uri('audio/wav'),
    _data_uri('application/pdf'),
    _data_uri('text/plain'),
    'https://example.com/cat.png',
    'not-a-data-uri',
    f'data:image/png;base32,{_B64}',
    f'data:image/svg+xml;charset=utf-8;base64,{_B64}',
)


@pytest.mark.parametrize('data_uri', IMAGE_DATA_URIS)
def test_base64_image_url_prefix_matches_image_data_uris(data_uri):
    assert files.BASE64_IMAGE_URL_PREFIX.match(data_uri)


@pytest.mark.parametrize('data_uri', NON_IMAGE_DATA_URIS)
def test_base64_image_url_prefix_rejects_non_image_data_uris(data_uri):
    assert files.BASE64_IMAGE_URL_PREFIX.match(data_uri) is None


def test_base64_image_url_prefix_is_anchored_at_start():
    wrapped = f'prefix {_data_uri("image/png")}'
    assert files.BASE64_IMAGE_URL_PREFIX.match(wrapped) is None


@pytest.mark.parametrize(
    'mime',
    ('image/svg+xml', 'image/x-icon', 'image/x-adobe-dng', 'image/png', 'image/vnd.microsoft.icon'),
)
def test_get_image_url_from_base64_accepts_structured_mime_subtypes(mime, monkeypatch):
    stored_url = '/api/v1/files/img-1/content'
    monkeypatch.setattr(files, 'get_image_data', AsyncMock(return_value=(b'bytes', mime)))
    monkeypatch.setattr(
        files,
        'upload_image',
        AsyncMock(return_value=(None, {'url': stored_url})),
    )

    result = asyncio.run(files.get_image_url_from_base64(None, _data_uri(mime), {}, None))

    assert result == stored_url
    files.get_image_data.assert_awaited_once()
    files.upload_image.assert_awaited_once()


@pytest.mark.parametrize('mime', ('image/svg+xml', 'image/x-icon', 'image/x-adobe-dng'))
def test_get_file_url_from_base64_stores_structured_mime_subtypes(mime, monkeypatch):
    stored_url = '/api/v1/files/img-2/content'
    monkeypatch.setattr(
        files,
        'get_image_url_from_base64',
        AsyncMock(return_value=stored_url),
    )

    result = asyncio.run(files.get_file_url_from_base64(None, _data_uri(mime), {}, None))

    assert result == stored_url
    files.get_image_url_from_base64.assert_awaited_once()


def test_get_file_url_from_base64_ignores_non_image_data_uris(monkeypatch):
    monkeypatch.setattr(files, 'get_image_url_from_base64', AsyncMock())
    monkeypatch.setattr(files, 'get_audio_url_from_base64', AsyncMock())

    result = asyncio.run(files.get_file_url_from_base64(None, _data_uri('application/pdf'), {}, None))

    assert result is None
    files.get_image_url_from_base64.assert_not_awaited()
    files.get_audio_url_from_base64.assert_not_awaited()
