import codecs
import posixpath
import re
import struct
from collections.abc import Iterator
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup
from lxml import etree
from open_webui.retrieval.loaders.base import Document

MAX_TEXT_LENGTH: int = 100 * 1024 * 1024


class TextLoader:
    def __init__(self, file_path, encoding=None):
        self.file_path = str(file_path)
        self.encoding = encoding

    def load(self) -> list[Document]:
        try:
            text = Path(self.file_path).read_text(encoding=self.encoding)
        except Exception as e:
            raise RuntimeError(f'Error loading {self.file_path}') from e
        return [
            Document(
                page_content=text,
                metadata={'source': self.file_path},
            )
        ]


class HTMLLoader(TextLoader):
    def load(self) -> list[Document]:
        with open(self.file_path, encoding=self.encoding) as file:
            soup = BeautifulSoup(file, 'lxml')
        return [
            Document(
                page_content=soup.get_text(),
                metadata={'source': self.file_path, 'title': str(soup.title.string) if soup.title else ''},
            )
        ]


_OOXML_MC = '{http://schemas.openxmlformats.org/markup-compatibility/2006}'
_DOCX_NS = (
    '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}',
    '{http://purl.oclc.org/ooxml/wordprocessingml/main}',
)
_DOCX_SKIP = tuple(ns + tag for ns in _DOCX_NS for tag in ('del', 'moveFrom'))
_DOCX_TEXT = tuple(ns + 't' for ns in _DOCX_NS)
_DOCX_PARA = tuple(ns + 'p' for ns in _DOCX_NS)
_DOCX_TXBX = tuple(ns + 'txbxContent' for ns in _DOCX_NS)
_DOCX_TOKENS = {
    ns + tag: value
    for ns in _DOCX_NS
    for tag, value in (('tab', '\t'), ('br', '\n'), ('cr', '\n'), ('noBreakHyphen', '-'))
}


def _docx_text(element: etree._Element) -> Iterator[str]:
    if element.tag in _DOCX_SKIP:
        return
    if element.tag == _OOXML_MC + 'AlternateContent':
        for branch in (*element.findall(_OOXML_MC + 'Choice'), *element.findall(_OOXML_MC + 'Fallback')):
            text = ''.join(_docx_text(branch))
            if text.strip():
                yield text
                return
        return
    if element.tag in _DOCX_TXBX:
        yield '\n\n'
    elif element.tag in _DOCX_TEXT and element.text:
        yield element.text
    elif element.tag in _DOCX_TOKENS:
        yield _DOCX_TOKENS[element.tag]
    for child in element:
        yield from _docx_text(child)
    if element.tag in _DOCX_PARA:
        yield '\n\n'


class DocxLoader(TextLoader):
    def load(self) -> list[Document]:
        with ZipFile(self.file_path) as archive:
            names = dict.fromkeys(archive.namelist())
            if 'word/document.xml' not in names:
                raise ValueError('The DOCX is missing its document body.')
            members = [
                *[name for name in names if re.fullmatch(r'word/header\d*\.xml', name)],
                'word/document.xml',
                *[name for name in names if re.fullmatch(r'word/footer\d*\.xml', name)],
            ]
            text = ''.join(part for member in members for part in _docx_text(_read_xml(archive, member))).strip()
        return [Document(page_content=text, metadata={'source': self.file_path})]


def _read_xml(archive, member):
    return etree.fromstring(archive.read(member), parser=etree.XMLParser(resolve_entities=False, no_network=True))


_PPTX_MAIN = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
_PPTX_DRAWING = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
_PPTX_BLOCKS = {
    _PPTX_MAIN + 'txBody': '\n',
    _PPTX_DRAWING + 'txBody': '\n',
    _PPTX_DRAWING + 'tbl': '\n',
    _PPTX_DRAWING + 'tr': '\t',
}
_PPTX_RELS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def _pptx_text(element: etree._Element) -> list[str]:
    if element.tag == _OOXML_MC + 'AlternateContent':
        for branch in (*element.findall(_OOXML_MC + 'Choice'), *element.findall(_OOXML_MC + 'Fallback')):
            texts = _pptx_text(branch)
            if ''.join(texts).strip():
                return texts
        return []
    if element.tag == _PPTX_DRAWING + 't' and element.text:
        return [element.text]
    if element.tag == _PPTX_DRAWING + 'br':
        return ['\n']
    parts = [text for child in element for text in _pptx_text(child)]
    if element.tag == _PPTX_DRAWING + 'p':
        return [''.join(parts)]
    if element.tag == _PPTX_DRAWING + 'tc':
        return [re.sub(r'(?<!\s)\s*[\n\t]\s*', ' ', ' '.join(parts)).strip()]
    if sep := _PPTX_BLOCKS.get(element.tag):
        text = sep.join(parts)
        return [text] if text.strip() else []
    return parts


class PptxLoader(TextLoader):
    def load(self) -> list[Document]:
        text_parts = []
        with ZipFile(self.file_path) as archive:
            names = set(archive.namelist())
            if 'ppt/presentation.xml' not in names:
                raise ValueError('The PPTX is missing its presentation document.')
            presentation = _read_xml(archive, 'ppt/presentation.xml')
            slide_refs = presentation.findall(f'{_PPTX_MAIN}sldIdLst/{_PPTX_MAIN}sldId')
            if not slide_refs:
                return [Document(page_content='', metadata={'source': self.file_path})]
            if 'ppt/_rels/presentation.xml.rels' not in names:
                raise ValueError('The PPTX is missing its presentation relationships.')
            rels = _read_xml(archive, 'ppt/_rels/presentation.xml.rels')
            targets = {
                rel.get('Id'): rel.get('Target')
                for rel in rels.findall('{*}Relationship')
                if rel.get('Id') and rel.get('Target') and (rel.get('TargetMode') or '').lower() != 'external'
            }
            seen = set()
            for slide_number, slide_ref in enumerate(slide_refs, 1):
                target = targets.get(slide_ref.get(_PPTX_RELS + 'id'))
                if not target:
                    continue
                parsed = urlsplit(target)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                path = unquote(parsed.path).replace('\\', '/')
                member = posixpath.normpath(posixpath.join('ppt', path).lstrip('/'))
                if member in seen:
                    continue
                seen.add(member)
                tree = _read_xml(archive, member).find(f'{_PPTX_MAIN}cSld/{_PPTX_MAIN}spTree')
                if tree is None:
                    continue
                slide_texts = [text for text in _pptx_text(tree) if text.strip()]
                if slide_texts:
                    text_parts.append(f'Slide {slide_number}:\n' + '\n'.join(slide_texts))
        return [Document(page_content='\n\n'.join(text_parts), metadata={'source': self.file_path})]


def _html_body_text(markup):
    soup = BeautifulSoup(markup, 'lxml')
    body = soup.body or soup
    for tag in body.find_all(['br', 'p', 'div', 'li', 'tr', 'td', 'th', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
        tag.append('\n')
    return body.get_text().strip()


class EpubLoader(TextLoader):
    def load(self) -> list[Document]:
        chapters = []
        with ZipFile(self.file_path) as archive:
            container = _read_xml(archive, 'META-INF/container.xml')
            rootfile = container.find('.//{*}rootfile')
            if rootfile is None or not rootfile.get('full-path'):
                raise ValueError('The EPUB is missing its package document.')
            package_path = rootfile.get('full-path')
            package = _read_xml(archive, package_path)
            manifest = {item.get('id'): item for item in package.findall('{*}manifest/{*}item')}
            seen = set()
            for ref in package.findall('{*}spine/{*}itemref'):
                item = manifest.get(ref.get('idref'))
                if item is None or item.get('media-type') not in ('application/xhtml+xml', 'text/html'):
                    continue
                href = urlsplit(item.get('href', ''))
                if href.scheme or href.netloc:
                    continue
                member = posixpath.normpath(posixpath.join(posixpath.dirname(package_path), unquote(href.path)))
                if member in seen:
                    continue
                seen.add(member)
                chapter = archive.read(member)
                encoding = 'utf-16' if chapter.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else 'utf-8-sig'
                chapters.append(_html_body_text(chapter.decode(encoding)))
        return [Document(page_content='\n\n'.join(chapters), metadata={'source': self.file_path})]


_ODT_TEXT = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
_ODT_OFFICE = '{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'


def _odt_text(element, in_paragraph=False):
    if element.tag in (_ODT_TEXT + 'tracked-changes', _ODT_OFFICE + 'annotation') or not isinstance(element.tag, str):
        return
    paragraph = element.tag in (_ODT_TEXT + 'p', _ODT_TEXT + 'h')
    if element.tag == _ODT_TEXT + 's':
        yield ' '
    elif element.tag == _ODT_TEXT + 'tab':
        yield '\t'
    elif element.tag == _ODT_TEXT + 'line-break':
        yield '\n'
    if (paragraph or in_paragraph) and element.text:
        yield element.text
    for child in element:
        yield from _odt_text(child, paragraph or in_paragraph)
        if (paragraph or in_paragraph) and child.tail:
            yield child.tail
    if paragraph:
        yield '\n'


class OdtLoader(TextLoader):
    def load(self) -> list[Document]:
        with ZipFile(self.file_path) as archive:
            root = _read_xml(archive, 'content.xml')
        body = root.find(f'{_ODT_OFFICE}body/{_ODT_OFFICE}text')
        if body is None:
            raise ValueError('The ODT is missing its document body.')
        return [Document(page_content=''.join(_odt_text(body)).strip(), metadata={'source': self.file_path})]


# Most Windows code pages have a Python cpNNN codec. These use different codec names.
_MSG_CODECS = {
    37: 'cp037',
    708: 'iso8859-6',
    1200: 'utf-16-le',
    1201: 'utf-16-be',
    10000: 'mac_roman',
    10001: 'shift_jis',
    10003: 'euc_kr',
    10006: 'mac_greek',
    10007: 'mac_cyrillic',
    10029: 'mac_latin2',
    10079: 'mac_iceland',
    10081: 'mac_turkish',
    12000: 'utf-32-le',
    12001: 'utf-32-be',
    20127: 'ascii',
    20273: 'cp273',
    20424: 'cp424',
    20866: 'koi8-r',
    20932: 'euc_jp',
    21866: 'koi8-u',
    50220: 'iso2022_jp',
    50221: 'iso2022_jp',
    50222: 'iso2022_jp',
    50225: 'iso2022_kr',
    51932: 'euc_jp',
    51936: 'gb2312',
    51949: 'euc_kr',
    52936: 'hz',
    54936: 'gb18030',
    65000: 'utf-7',
}


def _msg_encoding(codepage):
    if 28591 <= codepage <= 28606:
        return f'iso8859-{codepage - 28590}'
    return _MSG_CODECS.get(codepage, f'cp{codepage}')


def _msg_body(ole):
    # MS-OXMSG: a top-level message has a 32-byte header followed by 16-byte property entries.
    properties = '__properties_version1.0'
    if not ole.exists(properties):
        raise ValueError('The file does not contain an Outlook message.')
    props = ole.openstream(properties)
    props.seek(32)
    codepages = {}
    while len(entry := props.read(16)) == 16:
        tag, value = struct.unpack('<I4xI4x', entry)
        if tag in (0x3FDE0003, 0x3FFD0003):  # Internet and message code pages (PtypInteger32)
            codepages[tag] = value
    message_cp = codepages.get(0x3FFD0003, 28605)
    body_cp = codepages.get(0x3FDE0003, message_cp)

    # Read only the root HTML (1013) or plain body (1000), never attachment streams.
    for tag, encoding in (
        ('10130102', _msg_encoding(body_cp)),  # binary HTML
        ('1013001F', 'utf-16-le'),
        ('1013001E', _msg_encoding(message_cp)),
        ('1000001F', 'utf-16-le'),
        ('1000001E', _msg_encoding(body_cp)),
    ):
        stream = f'__substg1.0_{tag}'
        if ole.exists(stream):
            raw = ole.openstream(stream).read()
            if raw:
                text = raw.decode(encoding).rstrip('\x00')
                if text:
                    return _html_body_text(text) if tag.startswith('1013') else text
    return ''


class MsgLoader(TextLoader):
    def load(self) -> list[Document]:
        import olefile

        with open(self.file_path, 'rb') as stream:
            signature = stream.read(8)
            stream.seek(0)
            if signature == olefile.MAGIC:
                with olefile.OleFileIO(stream) as ole:
                    text = _msg_body(ole)
            else:
                # Some .msg uploads contain an RFC 5322 email instead of an Outlook binary.
                email = BytesParser(policy=policy.default).parse(stream)
                if not any(header in email for header in ('From', 'To', 'Subject', 'Date', 'MIME-Version')):
                    raise ValueError('The file does not contain a recognized email message.')
                part = email.get_body(preferencelist=('html', 'plain'))
                text = part.get_content() if part is not None else ''
                if part is not None and part.get_content_type() == 'text/html':
                    text = _html_body_text(text)
        return [Document(page_content=text, metadata={'source': self.file_path})]


class ExcelLoader(TextLoader):
    def load(self) -> list[Document]:
        import pandas as pd
        from msoffcrypto import OfficeFile

        with open(self.file_path, 'rb') as file:
            try:
                is_encrypted = OfficeFile(file).is_encrypted()
            except Exception:
                # Not an Office file or too damaged to tell; reading it fails below.
                is_encrypted = False
        if is_encrypted:
            raise ValueError('XLSX file is password protected.')

        xls = pd.ExcelFile(self.file_path, engine='calamine')
        text_parts = []
        for sheet_name in xls.sheet_names:
            df = pd.read_excel(xls, sheet_name=sheet_name)
            text_parts.append(f'Sheet: {sheet_name}\n{df.to_string(index=False)}')
        text = '\n\n'.join(text_parts)
        if len(text) > MAX_TEXT_LENGTH:
            text = re.sub(' {2,}', '  ', text)
        return [Document(page_content=text, metadata={'source': self.file_path})]


class DocumentIntelligenceLoader:
    def __init__(self, file_path, api_endpoint, api_key=None, azure_credential=None, api_model='prebuilt-layout'):
        if (api_key is None) == (azure_credential is None):
            raise ValueError('Provide exactly one of api_key or azure_credential.')
        self.file_path = file_path
        self.api_endpoint = api_endpoint
        self.api_key = api_key
        self.azure_credential = azure_credential
        self.api_model = api_model

    def load(self) -> list[Document]:
        from azure.ai.documentintelligence import DocumentIntelligenceClient
        from azure.core.credentials import AzureKeyCredential

        credential = self.azure_credential if self.azure_credential is not None else AzureKeyCredential(self.api_key)
        with DocumentIntelligenceClient(self.api_endpoint, credential) as client, open(self.file_path, 'rb') as file:
            result = client.begin_analyze_document(
                self.api_model,
                body=file,
                content_type='application/octet-stream',
                output_content_format='markdown',
            ).result()
        return [Document(page_content=result.content, metadata=result.as_dict())]
