"""Null `files` on stored chat messages must not crash middleware list iteration.

`dict.get('files', [])` still returns None when the key is present with a JSON null
value. These tests load the production helpers from middleware.py without importing
the rest of the app (no model calls, no API keys).
"""

from __future__ import annotations

import ast
import html
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MIDDLEWARE_PATH = REPO_ROOT / 'backend' / 'open_webui' / 'utils' / 'middleware.py'
MISC_PATH = REPO_ROOT / 'backend' / 'open_webui' / 'utils' / 'misc.py'

NULL_FILES_MESSAGE = {'role': 'user', 'files': None, 'content': 'hi'}


def _load_named_function(path: Path, name: str, namespace: dict):
    source = path.read_text()
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            snippet = ast.get_source_segment(source, node)
            exec(compile(snippet, str(path), 'exec'), namespace)
            return namespace[name]
    raise AssertionError(f'{name} not found in {path}')


def _find_image_injection_loop(node):
    if isinstance(node, ast.For):
        hint = ast.unparse(node)
        if 'image_files' in hint and "message.get('files')" in hint:
            return node
    for child in ast.iter_child_nodes(node):
        found = _find_image_injection_loop(child)
        if found is not None:
            return found
    return None


def _load_image_injection(namespace: dict):
    source = MIDDLEWARE_PATH.read_text()
    tree = ast.parse(source)
    payload = next(
        node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'process_chat_payload'
    )
    loop = _find_image_injection_loop(payload)
    if loop is None:
        raise AssertionError('image injection loop not found in process_chat_payload')

    loop_src = textwrap.dedent(ast.get_source_segment(source, loop))
    wrapper = (
        'def inject_image_files_into_messages(messages):\n'
        "    form_data = {'messages': messages}\n" + textwrap.indent(loop_src, '    ') + '\n'
    )
    exec(compile(wrapper, str(MIDDLEWARE_PATH), 'exec'), namespace)
    return namespace['inject_image_files_into_messages']


_NS = {
    'html': html,
    'is_raster_image_content_type': _load_named_function(MISC_PATH, 'is_raster_image_content_type', {}),
}
get_images_from_messages = _load_named_function(MIDDLEWARE_PATH, 'get_images_from_messages', _NS)
add_file_context = _load_named_function(MIDDLEWARE_PATH, 'add_file_context', _NS)
inject_image_files_into_messages = _load_image_injection(_NS)


def test_dict_get_default_does_not_replace_null():
    """The pre-fix pattern raises when `files` is JSON null."""
    with pytest.raises(TypeError, match='not iterable'):
        for _file in NULL_FILES_MESSAGE.get('files', []):
            pass


def test_get_images_from_messages_null_files():
    assert get_images_from_messages([NULL_FILES_MESSAGE]) == []


def test_add_file_context_null_files():
    messages = [dict(NULL_FILES_MESSAGE)]
    result = add_file_context(messages)
    assert result[0]['content'] == 'hi'
    assert result[0]['files'] is None


def test_image_injection_null_files():
    messages = [dict(NULL_FILES_MESSAGE)]
    inject_image_files_into_messages(messages)
    assert messages[0]['content'] == 'hi'
    assert messages[0]['files'] is None


def test_get_images_from_messages_keeps_image_urls():
    messages = [
        {
            'role': 'user',
            'content': 'hi',
            'files': [{'type': 'image', 'url': 'http://example.com/a.png'}],
        }
    ]
    assert get_images_from_messages(messages) == [['http://example.com/a.png']]


def test_add_file_context_keeps_attachment_tags():
    messages = [
        {
            'role': 'user',
            'content': 'hi',
            'files': [{'type': 'file', 'id': 'file-1', 'url': 'http://example.com/doc.pdf', 'name': 'doc.pdf'}],
        }
    ]
    result = add_file_context(messages)
    assert result[0]['content'].startswith('<attached_files>')
    assert 'doc.pdf' in result[0]['content']
    assert result[0]['content'].endswith('hi')


def test_image_injection_keeps_image_url_parts():
    messages = [
        {
            'role': 'user',
            'content': 'hi',
            'files': [{'type': 'image', 'url': 'http://example.com/a.png'}],
        }
    ]
    inject_image_files_into_messages(messages)
    assert messages[0]['content'][0] == {'type': 'text', 'text': 'hi'}
    assert messages[0]['content'][1]['image_url']['url'] == 'http://example.com/a.png'
