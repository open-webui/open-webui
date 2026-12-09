import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def _load_mistral_module():
    """Load backend/open_webui/retrieval/loaders/mistral.py with minimal stubs."""
    repo_backend = Path(__file__).resolve().parents[1] / 'backend'
    mistral_path = repo_backend / 'open_webui' / 'retrieval' / 'loaders' / 'mistral.py'

    stubs = {}
    if 'langchain_core.documents' not in sys.modules:
        lc = types.ModuleType('langchain_core')
        lc_docs = types.ModuleType('langchain_core.documents')

        class _Document:
            def __init__(self, page_content='', metadata=None):
                self.page_content = page_content
                self.metadata = metadata or {}

        lc_docs.Document = _Document
        stubs['langchain_core'] = lc
        stubs['langchain_core.documents'] = lc_docs

    if 'open_webui.env' not in sys.modules:
        ow = types.ModuleType('open_webui')
        ow.__path__ = []
        ow_env = types.ModuleType('open_webui.env')
        ow_env.ENABLE_FORWARD_USER_INFO_HEADERS = False
        ow_env.GLOBAL_LOG_LEVEL = 'INFO'
        ow_utils = types.ModuleType('open_webui.utils')
        ow_headers = types.ModuleType('open_webui.utils.headers')
        ow_headers.include_user_info_headers = lambda headers, user: headers
        stubs.update(
            {
                'open_webui': ow,
                'open_webui.env': ow_env,
                'open_webui.utils': ow_utils,
                'open_webui.utils.headers': ow_headers,
            }
        )

    for name, mod in stubs.items():
        sys.modules.setdefault(name, mod)

    spec = importlib.util.spec_from_file_location('open_webui.retrieval.loaders.mistral', mistral_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules['open_webui.retrieval.loaders.mistral'] = module
    spec.loader.exec_module(module)
    return module


mistral_mod = _load_mistral_module()
MISTRAL_OCR_DOCUMENT_EXTENSIONS = mistral_mod.MISTRAL_OCR_DOCUMENT_EXTENSIONS
MISTRAL_OCR_IMAGE_EXTENSIONS = mistral_mod.MISTRAL_OCR_IMAGE_EXTENSIONS
MISTRAL_OCR_SUPPORTED_EXTENSIONS = mistral_mod.MISTRAL_OCR_SUPPORTED_EXTENSIONS
MistralLoader = mistral_mod.MistralLoader


def test_supported_extensions_cover_documents_and_images():
    assert {'pdf', 'docx', 'pptx', 'xlsx', 'epub', 'odt', 'txt', 'ipynb'}.issubset(MISTRAL_OCR_DOCUMENT_EXTENSIONS)
    assert {'jpg', 'jpeg', 'png', 'avif', 'tiff', 'gif', 'heic', 'heif', 'bmp', 'webp'}.issubset(
        MISTRAL_OCR_IMAGE_EXTENSIONS
    )
    assert 'ods' not in MISTRAL_OCR_SUPPORTED_EXTENSIONS
    assert 'odp' not in MISTRAL_OCR_SUPPORTED_EXTENSIONS


@pytest.mark.parametrize(
    ('filename', 'expected_mime', 'expected_doc_type', 'expected_url_key'),
    [
        ('report.pdf', 'application/pdf', 'document_url', 'document_url'),
        (
            'slides.pptx',
            'application/vnd.openxmlformats-officedocument.presentationml.presentation',
            'document_url',
            'document_url',
        ),
        (
            'doc.docx',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'document_url',
            'document_url',
        ),
        ('notes.odt', 'application/vnd.oasis.opendocument.text', 'document_url', 'document_url'),
        ('photo.png', 'image/png', 'image_url', 'image_url'),
        ('photo.heic', 'image/heic', 'image_url', 'image_url'),
        ('photo.webp', 'image/webp', 'image_url', 'image_url'),
    ],
)
def test_mistral_loader_mime_and_payload_routing(tmp_path, filename, expected_mime, expected_doc_type, expected_url_key):
    file_path = tmp_path / filename
    file_path.write_bytes(b'dummy-content')

    loader = MistralLoader(base_url='https://api.mistral.ai/v1', api_key='test-key', file_path=str(file_path))
    assert loader.mime_type == expected_mime
    assert loader._get_file_data_url().startswith(f'data:{expected_mime};base64,')

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = b'{"pages": []}'
    mock_response.json.return_value = {'pages': []}

    with patch.object(mistral_mod.requests, 'post', return_value=mock_response) as mock_post:
        loader._process_ocr('https://signed.example/file')

    payload = mock_post.call_args.kwargs['json']
    assert payload['document'] == {
        'type': expected_doc_type,
        expected_url_key: 'https://signed.example/file',
    }


def test_mistral_loader_upload_uses_resolved_mime(tmp_path):
    file_path = tmp_path / 'image.png'
    file_path.write_bytes(b'png-bytes')

    loader = MistralLoader(base_url='https://api.mistral.ai/v1', api_key='test-key', file_path=str(file_path))

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = b'{"id": "file-123"}'
    mock_response.json.return_value = {'id': 'file-123'}

    with patch.object(mistral_mod.requests, 'post', return_value=mock_response) as mock_post:
        file_id = loader._upload_file()

    assert file_id == 'file-123'
    uploaded_file_tuple = mock_post.call_args.kwargs['files']['file']
    assert uploaded_file_tuple[0] == 'image.png'
    assert uploaded_file_tuple[2] == 'image/png'
