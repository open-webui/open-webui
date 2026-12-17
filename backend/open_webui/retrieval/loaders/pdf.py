import datetime as dt
import io
import logging
from pathlib import Path
from typing import Any

from open_webui.env import RAPIDOCR_PARAMS
from open_webui.retrieval.loaders.base import BaseLoader, Document

log = logging.getLogger(__name__)

_MAX_CONTENT_BYTES = 64 * 1024 * 1024
_MAX_PAGE_CHARS = 500_000
_MAX_EXTRACTED_CHARS = 10_000_000


# BaseException bypasses pypdf's except-Exception wrapper around XForm extraction.
class _LimitExceeded(BaseException):
    pass


class PDFLoader(BaseLoader):
    def __init__(self, file_path, *, extract_images=False, mode='page'):
        if mode not in ('single', 'page'):
            raise ValueError("PDF mode must be 'single' or 'page'")
        self.file_path = str(Path(file_path).expanduser())
        self.extract_images = extract_images
        self.mode = mode
        self.ocr = None

    def lazy_load(self):
        from pypdf import PdfReader

        with open(self.file_path, 'rb') as file:
            reader = PdfReader(file)
            metadata = {'producer': 'PyPDF', 'creator': 'PyPDF', 'creationdate': ''}
            for key, value in (reader.metadata or {}).items():
                key = key.removeprefix('/').lower()
                value = value if type(value) in (str, int) else str(value)
                if key in ('creationdate', 'moddate') and isinstance(value, str):
                    try:
                        value = dt.datetime.strptime(value.replace("'", ''), 'D:%Y%m%d%H%M%S%z').isoformat()
                    except ValueError:
                        pass
                metadata[key] = (
                    value.strip()
                    if isinstance(value, str) and key not in ('creationdate', 'moddate', 'page_count', 'file_path')
                    else value
                )
            metadata.update(source=self.file_path, total_pages=len(reader.pages))
            labels = reader.page_labels if self.mode == 'page' else None
            texts = []
            budget = {
                'bytes': min(max(1024 * 1024, Path(self.file_path).stat().st_size * 100), _MAX_CONTENT_BYTES),
                'chars': _MAX_EXTRACTED_CHARS,
            }
            for index, page in enumerate(reader.pages):
                text = self._extract_page_text(page, budget)
                if self.extract_images:
                    image_text = self._extract_images(page)
                    if image_text:
                        text = self._merge_image_text(text, image_text)
                text = text.strip()
                if self.mode == 'page':
                    yield Document(page_content=text, metadata={**metadata, 'page': index, 'page_label': labels[index]})
                else:
                    texts.append(text)
            if self.mode == 'single':
                yield Document(page_content='\n\f'.join(texts), metadata=metadata)

    @staticmethod
    def _text_op_chars(operator: bytes, operands: Any) -> int:
        if operator == b'TJ' and operands and isinstance(operands[0], list):
            return max(1, sum(len(item) for item in operands[0] if isinstance(item, (str, bytes))))
        if operator in (b'Tj', b"'", b'"') and operands and isinstance(operands[-1], (str, bytes)):
            return max(1, len(operands[-1]))
        return 0

    @staticmethod
    def _extract_page_text(page: Any, budget: dict[str, int]) -> str:
        from pypdf import apply_configuration
        from pypdf.errors import LimitReachedError

        page_char_limit = min(_MAX_PAGE_CHARS, budget['chars'])
        page_chars = 0
        page_input_chars = 0

        def count_text(text: str, *_: Any) -> None:
            nonlocal page_chars
            page_chars += len(text)
            if page_chars > page_char_limit:
                raise _LimitExceeded

        def count_op(operator: bytes, operands: Any, *_: Any) -> None:
            nonlocal page_input_chars
            page_input_chars += PDFLoader._text_op_chars(operator, operands)
            if page_input_chars > page_char_limit * 2:
                raise _LimitExceeded

        byte_limit = max(1, budget['bytes'])
        try:
            with apply_configuration(
                zlib_maximum_output_length=byte_limit,
                array_based_stream_maximum_output_length=byte_limit,
                lzw_maximum_output_length=byte_limit,
                run_length_maximum_output_length=byte_limit,
                brotli_maximum_output_length=byte_limit,
            ):
                try:
                    contents = page.get_contents()
                except AttributeError:
                    contents = None
                if contents is not None:
                    budget['bytes'] -= len(contents.get_data())
                    del contents
                    if budget['bytes'] < 0:
                        raise LimitReachedError
                text = page.extract_text(visitor_operand_before=count_op, visitor_text=count_text)
        except LimitReachedError:
            raise ValueError('PDF content is too large after decompression') from None
        except _LimitExceeded:
            raise ValueError('PDF extracted text exceeds limit') from None
        budget['chars'] -= page_chars
        return text

    @staticmethod
    def _merge_image_text(text, image_text):
        # Insert before the final paragraphs/footer where possible, matching existing chunks.
        position, separator = len(text), '\n\n'
        for _ in range(2):
            for delimiter in ('\n\n\n', '\n\n'):
                found = text.rfind(delimiter, 0, position)
                if found >= 0:
                    position, separator = found, delimiter
                    break
            else:
                break
        return text[:position] + separator + image_text + text[position:]

    def _extract_images(self, page):
        import numpy as np
        from PIL import Image, UnidentifiedImageError

        if '/Resources' not in page or '/XObject' not in page['/Resources']:
            return ''
        texts = []
        xobjects = page['/Resources']['/XObject']
        for name in xobjects:
            try:
                stream = xobjects[name]
                if stream.get('/Subtype') != '/Image':
                    continue
                try:
                    # Encoded images, including CMYK JPEGs, can go straight to Pillow.
                    image = Image.open(io.BytesIO(stream.get_data()), formats=('JPEG', 'JPEG2000'))
                except UnidentifiedImageError:
                    image = stream.decode_as_image()
                pixels = np.array(image.convert('RGB'))
            except Exception as e:
                log.warning('Skipping unreadable PDF image %s: %s', name, e)
                continue

            if self.ocr is None:
                from rapidocr import RapidOCR

                self.ocr = RapidOCR(params=RAPIDOCR_PARAMS)
            result = self.ocr(pixels)
            if result and result.txts:
                texts.append('\n'.join(result.txts).strip())
        return '\n\n' + '\n'.join(filter(None, texts)) + '\n\n' if any(texts) else ''
