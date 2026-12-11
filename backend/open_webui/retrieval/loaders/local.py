import codecs
import posixpath
import struct
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup
from lxml import etree
from open_webui.retrieval.loaders.base import Document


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


class DocxLoader(TextLoader):
    def load(self) -> list[Document]:
        import docx2txt

        return [
            Document(
                page_content=docx2txt.process(Path(self.file_path).expanduser()),
                metadata={'source': self.file_path},
            )
        ]


def _read_xml(archive, member):
    return etree.fromstring(archive.read(member), parser=etree.XMLParser(resolve_entities=False, no_network=True))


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
