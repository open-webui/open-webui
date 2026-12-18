import datetime as dt
import io
import logging
from pathlib import Path

from open_webui.env import PDF_LOADER_MAX_CONTENT_BYTES, PDF_LOADER_MAX_TEXT_CHARS, RAPIDOCR_PARAMS
from open_webui.retrieval.loaders.base import BaseLoader, Document

log = logging.getLogger(__name__)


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
            budget = {'bytes': PDF_LOADER_MAX_CONTENT_BYTES, 'chars': PDF_LOADER_MAX_TEXT_CHARS}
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
    def _text_op_chars(operator, operands):
        if operator == b'TJ' and operands and isinstance(operands[0], list):
            return max(1, sum(len(item) for item in operands[0] if isinstance(item, (str, bytes))))
        if operator in (b'Tj', b"'", b'"') and operands and isinstance(operands[-1], (str, bytes)):
            return max(1, len(operands[-1]))
        return 0

    @staticmethod
    def _extract_page_text(page, budget):
        """Extract a page's text, spending the PDF's remaining byte and character budget."""
        from pypdf import apply_configuration
        from pypdf.errors import LimitReachedError

        chars = 0
        input_chars = 0

        def count_text(text, *_):
            nonlocal chars
            chars += len(text)
            if budget['chars'] is not None and chars > budget['chars']:
                raise _LimitExceeded

        # pypdf can buffer a page's text before emitting it, so also count the text operators as they run.
        def count_op(operator, operands, *_):
            nonlocal input_chars
            input_chars += PDFLoader._text_op_chars(operator, operands)
            # CID fonts encode each character in two bytes.
            if budget['chars'] is not None and input_chars > budget['chars'] * 2:
                raise _LimitExceeded

        limits = {}
        if budget['bytes'] is not None:
            limits = dict.fromkeys(
                (
                    'zlib_maximum_output_length',
                    'array_based_stream_maximum_output_length',
                    'lzw_maximum_output_length',
                    'run_length_maximum_output_length',
                    'brotli_maximum_output_length',
                ),
                max(1, budget['bytes']),
            )
        try:
            with apply_configuration(**limits):
                if budget['bytes'] is not None:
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
        if budget['chars'] is not None:
            budget['chars'] -= chars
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
