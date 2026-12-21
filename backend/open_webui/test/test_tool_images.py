import base64
import io
import os
import sys

from PIL import Image

os.environ.setdefault('WEBUI_SECRET_KEY', 'test-secret-key-for-tool-image-tests')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from open_webui.utils.validate import validate_tool_image, validate_tool_image_data_uri


def _data_uri(data: bytes) -> str:
    return f'data:image/png;base64,{base64.b64encode(data).decode()}'


def _png() -> bytes:
    output = io.BytesIO()
    Image.new('RGB', (1, 1), 'red').save(output, format='PNG')
    return output.getvalue()


def test_validate_tool_image_rejects_truncated_bytes():
    image = _png()

    assert validate_tool_image(image)
    assert not validate_tool_image(image[:-12])


def test_validate_tool_image_data_uri_rejects_truncated_image():
    assert validate_tool_image_data_uri(_data_uri(_png()))
    assert not validate_tool_image_data_uri(_data_uri(_png()[:-12]))
