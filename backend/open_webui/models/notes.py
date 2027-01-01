import json
import re
import time
import uuid
from copy import deepcopy
from html import escape
from typing import Literal, Optional

import markdown
from bs4 import BeautifulSoup
from open_webui.models.notifications import emit_changes
from open_webui.models.comments import delete_resource_comments
from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.access_grants import AccessGrantModel, AccessGrants
from open_webui.models.groups import Groups
from open_webui.models.pins import Pins, ResourcePin, delete_resource_pins
from open_webui.models.tags import ResourceTag, Tags, delete_resource_tags, get_tag_id, resource_tag_filter
from open_webui.models.users import User, UserModel, UserResponse
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import limit_search_terms
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    ForeignKey,
    Index,
    Text,
    and_,
    case,
    cast,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession


class NotePageConflict(ValueError):
    pass


SEARCH_OPERATOR = re.compile(r'(tag|folder):(?:"([^"]*)"|(\S+))|\[([^:\]]+)(?::([^\]]*))?\]')


def parse_search_operators(query: str) -> tuple[str, list[tuple[str, str]]]:
    """Split Obsidian-style operators (tag:x, folder:"x y", [property:value], [property]) from free text."""
    operators = [
        (match[1], match[2] if match[2] is not None else match[3])
        if match[1]
        else (match[4].strip(), (match[5] or '').strip())
        for match in SEARCH_OPERATOR.finditer(query)
    ]
    return SEARCH_OPERATOR.sub(' ', query).strip(), operators


class NotePageOperation(BaseModel):
    action: Literal['create', 'rename', 'duplicate', 'reorder', 'move', 'delete']
    page_id: str | None = None
    new_id: str | None = None
    parent_id: str | None = None
    before_id: str | None = None
    title: str | None = Field(default=None, max_length=200)
    order: list[str] | None = None
    revision: int = Field(ge=0)


def order_pages(pages: list[dict]) -> list[dict]:
    """Keep sibling order while storing each subtree together, parent first."""
    ids = {page['id'] for page in pages}
    if len(ids) != len(pages):
        raise ValueError('Page IDs must be unique')
    children: dict[str | None, list[dict]] = {}
    for page in pages:
        if page['id'] == 'main':
            page['parent_id'] = None
        else:
            page.setdefault('parent_id', None)
        parent = page['parent_id']
        if parent is not None and parent not in ids:
            raise ValueError('Parent page no longer exists')
        children.setdefault(parent, []).append(page)
    ordered = []
    roots = children.get(None, [])
    roots.sort(key=lambda page: page['id'] != 'main')
    stack = list(reversed(roots))
    while stack:
        page = stack.pop()
        ordered.append(page)
        stack.extend(reversed(children.get(page['id'], [])))
    if len(ordered) != len(pages):
        raise ValueError('A page cannot be nested inside itself or its subpages')
    return ordered


def subtree_ids(pages: list[dict], page_id: str) -> set[str]:
    # Tabs are in preorder, so all ancestors precede their descendants.
    result = {page_id}
    for page in pages:
        if page.get('parent_id') in result:
            result.add(page['id'])
    return result


def page_paths(pages: list[dict]) -> dict[str, str]:
    paths = {}
    for page in pages:
        parent_path = paths.get(page.get('parent_id'))
        paths[page['id']] = f'{parent_path} / {page["title"]}' if parent_path else page['title']
    return paths


def get_content_files(content: dict | None) -> list[dict]:
    """Attachment blocks are authoritative; text attaches the links in file_ids, or all links if it has no list."""
    if not isinstance(content, dict):
        return []
    document = content.get('json')
    files = {}
    if isinstance(document, dict):
        stack = [document]
        while stack:
            node = stack.pop()
            if not isinstance(node, dict):
                continue
            if node.get('type') == 'fileAttachment':
                attrs = node.get('attrs') or {}
                file_id = attrs.get('id')
                if isinstance(file_id, str) and re.fullmatch(r'[\w-]+', file_id):
                    files[file_id] = {
                        'type': 'file',
                        'id': file_id,
                        'name': attrs.get('name') or file_id,
                        'size': attrs.get('size', 0),
                    }
            stack.extend(reversed(node.get('content') or []))
    else:
        html = content.get('html') or markdown.markdown(content.get('md') or '')
        file_ids = content.get('file_ids')
        for link in BeautifulSoup(html, 'html.parser').find_all('a', href=True):
            match = re.fullmatch(r'/api/v1/files/([\w-]+)/content', link['href'])
            if match and (file_ids is None or match[1] in file_ids):
                file_id = match[1]
                files[file_id] = {'type': 'file', 'id': file_id, 'name': link.get_text() or file_id, 'size': 0}
    return list(files.values())


NOTE_HREF = re.compile(r'(?:https?://[^/\s]+)?/notes/([\w-]+)(?:\?page=([\w-]+))?(?:#([\w-]+))?')
# Obsidian's tag rule: letters, digits, _, - and / for nesting, with at least one non-digit.
INLINE_TAG = re.compile(r'(?<![\w#&/])#([\w/-]*[^\W\d][\w/-]*)')
MAX_LINK_CONTEXT_LENGTH = 2_000


def get_content_links(content: dict | None) -> list[dict]:
    """Links and embeds a page makes to notes; editor nodes are authoritative, HTML/Markdown covers external writers."""
    if not isinstance(content, dict):
        return []
    links = []

    def add(href_or_attrs, kind: str, block: dict | None, context: str):
        if isinstance(href_or_attrs, dict):
            target = (href_or_attrs.get('noteId'), href_or_attrs.get('pageId'), href_or_attrs.get('blockId'))
        else:
            match = NOTE_HREF.fullmatch(href_or_attrs or '')
            if not match:
                return
            target = match.groups()
        if target[0] and target[0] != 'new':
            links.append(
                {
                    'target_note_id': target[0],
                    'target_page_id': target[1] or None,
                    'target_block_id': target[2] or None,
                    'kind': kind,
                    'context': context,
                    'source_block_id': ((block or {}).get('attrs') or {}).get('id'),
                }
            )

    document = content.get('json')
    if isinstance(document, dict):
        stack = [(document, None, '')]
        while stack:
            node, block, context = stack.pop()
            if not isinstance(node, dict):
                continue
            children = node.get('content') or []
            if node.get('type') == 'noteEmbed' or any(
                isinstance(child, dict) and child.get('type') in ('text', 'noteLink') for child in children
            ):
                block = node
                context = ''.join(c.get('text') or '' for c in children if isinstance(c, dict))[
                    :MAX_LINK_CONTEXT_LENGTH
                ]
            if node.get('type') in ('noteLink', 'noteEmbed'):
                add(node.get('attrs') or {}, 'embed' if node['type'] == 'noteEmbed' else 'link', block, context)
            for mark in node.get('marks') or []:
                if isinstance(mark, dict) and mark.get('type') == 'link':
                    add((mark.get('attrs') or {}).get('href'), 'link', block, context)
            stack.extend((child, block, context) for child in reversed(children))
    else:
        html = content.get('html') or markdown.markdown(content.get('md') or '')
        soup = BeautifulSoup(html, 'html.parser')
        contexts = {}
        # Children first, so nested text is only joined once.
        for tag in [*reversed(soup.find_all()), soup]:
            text = ''.join(contexts[id(c)] if id(c) in contexts else c.get_text() for c in tag.contents)
            contexts[id(tag)] = text[:MAX_LINK_CONTEXT_LENGTH]
        for link in soup.find_all('a', href=True):
            add(link['href'], 'link', None, contexts[id(link.parent)])
    return links


def get_content_tags(content: dict | None) -> list[str]:
    """Inline #tags written in a page's text, outside code and links."""
    if not isinstance(content, dict):
        return []
    document = content.get('json')
    if isinstance(document, dict):
        texts = []
        stack = [document]
        while stack:
            node = stack.pop()
            if not isinstance(node, dict) or node.get('type') == 'codeBlock':
                continue
            marks = {mark.get('type') for mark in node.get('marks') or [] if isinstance(mark, dict)}
            if node.get('type') == 'text' and not marks & {'code', 'link'}:
                texts.append(node.get('text', ''))
            stack.extend(reversed(node.get('content') or []))
        text = '\n'.join(texts)
    else:
        text = re.sub(r'```.*?```|`[^`]*`', '', content.get('md') or '', flags=re.S)
    return list(dict.fromkeys(match.rstrip('/') for match in INLINE_TAG.findall(text)))


def page_tags(data: dict) -> dict[str, str]:
    """Inline tags across a note's pages, as {tag id: name as first written}."""
    tags = {}
    for page in data['pages']:
        for name in get_content_tags(page['content']):
            tags.setdefault(get_tag_id(name), name)
    tags.pop('none', None)
    return tags


def migrate_page_files(page: dict, files: list[dict]) -> None:
    """Consume legacy attachment lists once, preserving existing content and inline images."""
    content = page['content']
    if 'file_ids' in content:
        content['file_ids'] += [file['id'] for file in files if isinstance(file, dict) and file.get('id')]
    existing = {file['id'] for file in get_content_files(content)}
    changed = False
    for file in files:
        if not isinstance(file, dict) or not file.get('id'):
            continue
        if file.get('type') == 'image':
            reference = f'data://{file["id"]}'
            url = file.get('url') or ''
            if not url:
                continue
            encoded = json.dumps(content)
            if reference in encoded:
                content.update(json.loads(encoded.replace(reference, json.dumps(url)[1:-1])))
                changed = True
        elif file['id'] not in existing:
            attrs = {'id': file['id'], 'name': file.get('name') or file['id'], 'size': file.get('size') or 0}
            href = f'/api/v1/files/{file["id"]}/content'
            block = f'<div data-file-id="{escape(file["id"], quote=True)}"><a href="{escape(href, quote=True)}">{escape(attrs["name"])}</a></div>'
            content['html'] = (content.get('html') or markdown.markdown(content.get('md') or '')) + block
            content['md'] = (
                (content.get('md') or '') + '\n\n' + f'[{attrs["name"].replace("[", "").replace("]", "")}]({href})'
            )
            if isinstance(content.get('json'), dict):
                content['json'].setdefault('content', []).append({'type': 'fileAttachment', 'attrs': attrs})
            existing.add(file['id'])
            changed = True
    if changed:
        # Old collaboration documents must not overwrite the migrated content.
        page['generation'] = page.get('generation', 0) + 1


def get_note_files(data: dict | None) -> list[dict]:
    return [file for page in normalize_pages(data)['pages'] for file in get_content_files(page['content'])]


def normalize_pages(data: dict | None, note_title: str | None = None) -> dict:
    data = deepcopy(data or {})
    if not data.get('pages'):
        data['pages'] = [
            {
                'id': 'main',
                'title': note_title or 'Untitled',
                'content': data.get('content') or {'json': None, 'html': '', 'md': ''},
                'revision': 0,
                'generation': 0,
            }
        ]
    if not any(page['id'] == 'main' for page in data['pages']):
        data['pages'].insert(
            0,
            {
                'id': 'main',
                'title': note_title or 'Untitled',
                'content': {'json': None, 'html': '', 'md': ''},
                'revision': 0,
                'generation': 0,
            },
        )
    if note_title is not None:
        for page in data['pages']:
            if page['id'] == 'main' and page.get('inherit_note_title', True):
                page['title'] = note_title or 'Untitled'
    data['pages'] = order_pages(data['pages'])
    legacy_files = data.pop('files', None) or []
    for page in data['pages']:
        files = page.pop('files', None)
        if files is None and legacy_files:
            # Old whole-note files belong to main; subpages only retain referenced images.
            if page['id'] == 'main':
                files = legacy_files
            else:
                references = json.dumps(page.get('content'))
                files = [
                    file
                    for file in legacy_files
                    if isinstance(file, dict)
                    and file.get('type') == 'image'
                    and f'data://{file.get("id")}' in references
                ]
        if files:
            migrate_page_files(page, files)
    data.setdefault('pages_revision', 0)
    data.pop('versions', None)
    # A derived projection keeps existing SQL search and whole-note retrieval cheap.
    pages = data['pages']
    paths = page_paths(pages)
    data['content'] = (
        deepcopy(pages[0]['content'])
        if len(pages) == 1
        else {
            'json': None,
            'md': '\n\n'.join(f'## {paths[p["id"]]}\n\n{p["content"].get("md", "")}' for p in pages),
            'html': '',
        }
    )
    data['search_text'] = '\n\n'.join(f'{paths[p["id"]]}\n{p["content"].get("md", "")}' for p in pages)
    return data


def get_page(data: dict, page_id: str | None = None) -> dict:
    pages = normalize_pages(data)['pages']
    if page_id is None:
        if len(pages) != 1:
            raise NotePageConflict('Select a page before editing this note')
        return pages[0]
    page = next((page for page in pages if page['id'] == page_id), None)
    if page is None:
        raise NotePageConflict('Page no longer exists')
    return page


def document_page(data: dict, document_id: str) -> dict:
    parts = document_id.split(':')
    if len(parts) == 2:
        page = get_page(data)
        if page.get('generation', 0) != 0:
            raise NotePageConflict('Reload this page before editing')
        return page
    if len(parts) != 5 or parts[2] != 'page':
        raise ValueError('Invalid note document ID')
    page = get_page(data, parts[3])
    if str(page.get('generation', 0)) != parts[4]:
        raise NotePageConflict('Page changed; reload before editing')
    return page


def apply_page_operation(data: dict, operation: NotePageOperation) -> dict:
    data = normalize_pages(data)
    pages = data['pages']
    if operation.action in ('create', 'duplicate'):
        if not operation.new_id:
            raise ValueError('A new page ID is required')
        uuid.UUID(operation.new_id)
        if any(p['id'] == operation.new_id for p in pages):
            return data
    if operation.revision != data['pages_revision']:
        raise NotePageConflict('Pages changed. Refresh and try again')
    if operation.action == 'create':
        title = (operation.title or '').strip()
        if not title:
            raise ValueError('Page title is required')
        pages.append(
            {
                'id': operation.new_id,
                'parent_id': operation.parent_id,
                'title': title,
                'content': {'json': None, 'html': '', 'md': ''},
                'revision': 0,
                'generation': 0,
            }
        )
    elif operation.action == 'reorder':
        order = operation.order or []
        if len(order) != len(pages) or set(order) != {p['id'] for p in pages}:
            raise ValueError('Order must contain each page exactly once')
        if order[0] != 'main':
            raise ValueError('The default page must stay first')
        lookup = {p['id']: p for p in pages}
        data['pages'] = [lookup[id] for id in order]
    else:
        page = next((p for p in pages if p['id'] == operation.page_id), None)
        if page is None:
            raise NotePageConflict('Page no longer exists')
        if page['id'] == 'main' and operation.action in ('move', 'delete'):
            raise ValueError('The default page cannot be moved or deleted')
        if operation.action == 'rename':
            title = (operation.title or '').strip()
            if not title:
                raise ValueError('Page title is required')
            page['title'] = title
            if page['id'] == 'main':
                page['inherit_note_title'] = False
        elif operation.action == 'move':
            parent_id = operation.parent_id
            if operation.before_id == 'main':
                raise ValueError('The default page must stay first')
            branch_ids = subtree_ids(pages, page['id'])
            if parent_id in branch_ids:
                raise ValueError('A page cannot be nested inside itself or its subpages')
            if parent_id is not None and not any(p['id'] == parent_id for p in pages):
                raise ValueError('Parent page no longer exists')
            branch = [p for p in pages if p['id'] in branch_ids]
            remaining = [p for p in pages if p['id'] not in branch_ids]
            position = len(remaining)
            if operation.before_id is not None:
                anchor = next((p for p in remaining if p['id'] == operation.before_id), None)
                if anchor is None or anchor['parent_id'] != parent_id:
                    raise ValueError('Move target must be a sibling in the destination')
                position = remaining.index(anchor)
            page['parent_id'] = parent_id
            data['pages'] = remaining[:position] + branch + remaining[position:]
        elif operation.action == 'delete':
            if len(pages) == 1:
                raise ValueError('A note must have at least one page')
            # Deleting one tab never silently deletes its children's content.
            for child in pages:
                if child['parent_id'] == page['id']:
                    child['parent_id'] = page['parent_id']
            pages.remove(page)
        elif operation.action == 'duplicate':
            branch_ids = subtree_ids(pages, page['id'])
            branch = [p for p in pages if p['id'] in branch_ids]
            ids = {p['id']: str(uuid.uuid5(uuid.UUID(operation.new_id), p['id'])) for p in branch}
            ids[page['id']] = operation.new_id
            if set(ids.values()) & {p['id'] for p in pages}:
                raise ValueError('A duplicated page ID already exists')
            copies = deepcopy(branch)
            for copy in copies:
                copy.update(
                    id=ids[copy['id']],
                    parent_id=ids.get(copy['parent_id'], copy['parent_id']),
                    revision=0,
                    generation=0,
                )
            copies[0]['title'] = page['title'][:193] + ' (Copy)'
            position = pages.index(branch[-1]) + 1
            pages[position:position] = copies
    data['pages_revision'] += 1
    return normalize_pages(data)


def update_page_content(
    data: dict, page_id: str | None, changes: dict, generation: int | None = None, revision: int | None = None
) -> dict:
    data = normalize_pages(data)
    target = get_page(data, page_id)
    page = next(p for p in data['pages'] if p['id'] == target['id'])
    if generation is not None and generation != page.get('generation', 0):
        raise NotePageConflict('Page changed; reload before editing')
    if revision is not None and revision != page.get('revision', 0):
        raise NotePageConflict('Page content changed. Read it again before editing')
    if 'content' in changes:
        content = changes['content']
        if not isinstance(content, dict) or any(
            key in content and not isinstance(content[key], str) for key in ('md', 'html')
        ):
            raise ValueError('Page content must contain text markdown and HTML')
        if not isinstance(content.get('json'), dict):
            content = {**content, 'file_ids': [file['id'] for file in get_content_files(page['content'])]}
        page['content'] = {'json': None, 'html': '', 'md': '', **deepcopy(content)}
        page['revision'] = page.get('revision', 0) + 1
        # Socket snapshots retain their generation. External replacements invalidate old documents.
        if generation is None:
            page['generation'] = page.get('generation', 0) + 1
    if 'files' in changes:
        raise ValueError('Attach files through page content')
    return normalize_pages(data)


def matching_page(data: dict, query: str = '') -> dict:
    pages = normalize_pages(data)['pages']
    paths = page_paths(pages)
    terms = limit_search_terms(query.lower().split())
    for require_all in (True, False):
        for page in pages:
            text = f'{paths[page["id"]]} {page["content"].get("md", "")}'.lower()
            if terms and (all(t in text for t in terms) if require_all else any(t in text for t in terms)):
                return page
    return pages[0]


# Note DB Schema


class Note(Base):
    __tablename__ = 'note'

    id = Column(Text, primary_key=True, unique=True)
    user_id = Column(Text)

    title = Column(Text)
    data = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)
    folder_id = Column(Text, nullable=True)

    created_at = Column(BigInteger)
    updated_at = Column(BigInteger)

    __table_args__ = (Index('ix_note_folder_id', 'folder_id'),)


def sanitize_note_data(data: Optional[dict]) -> Optional[dict]:
    """Sanitize malformed note.data so content.md is always markdown text."""
    if data is None:
        return None
    if not isinstance(data, dict):
        return {'content': {'md': str(data)}}

    content = data.get('content')
    if not isinstance(content, dict) or 'md' not in content or isinstance(content.get('md'), str):
        return data

    md = content.get('md') if content.get('md') is not None else ''
    if isinstance(md, (dict, list)):
        md = f'```json\n{JSONCodec.dumps(md, indent=2, ensure_ascii=False)}\n```'
    else:
        md = str(md)

    return {
        **data,
        'content': {
            **content,
            'md': md,
        },
    }


def sanitize_incoming_data(data: Optional[dict]) -> Optional[dict]:
    """Page content of a form. The server keeps the file list itself."""
    data = sanitize_note_data(data)
    content = (data or {}).get('content')
    if not isinstance(content, dict):
        return data
    if re.search(r'"(type|id)": \[', json.dumps(content.get('json'))):
        raise ValueError('Invalid page content')
    content = {key: value for key, value in content.items() if key != 'file_ids'}
    if not isinstance(content.get('json'), dict):
        content = {'html': '', 'md': '', **content, 'json': None, 'file_ids': []}
    return {**data, 'content': content}


class NoteModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str

    title: str
    data: Optional[dict] = None
    meta: Optional[dict] = None
    folder_id: Optional[str] = None
    is_pinned: Optional[bool] = False

    access_grants: list[AccessGrantModel] = Field(default_factory=list)

    created_at: int  # timestamp in epoch
    updated_at: int  # timestamp in epoch

    @field_validator('data', mode='before')
    @classmethod
    def sanitize_data(cls, data):
        return sanitize_note_data(data)


class NoteLink(Base):
    """One link or embed in a page, derived from its content on every write."""

    __tablename__ = 'note_link'

    id = Column(Text, primary_key=True)
    source_note_id = Column(Text, ForeignKey('note.id', ondelete='CASCADE'), nullable=False)
    source_page_id = Column(Text, nullable=False)
    source_block_id = Column(Text, nullable=True)
    # Targets are not foreign keys: a link to a deleted page stays, unresolved.
    target_note_id = Column(Text, nullable=False)
    target_page_id = Column(Text, nullable=True)
    target_block_id = Column(Text, nullable=True)
    kind = Column(Text, nullable=False)
    context = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        Index('ix_note_link_source_note_id', 'source_note_id'),
        Index('ix_note_link_target', 'target_note_id', 'target_page_id'),
    )


class NoteHistory(Base):
    """A page's content as it was, kept when an editing session ends and before it is replaced."""

    __tablename__ = 'note_history'

    id = Column(Text, primary_key=True)
    note_id = Column(Text, ForeignKey('note.id', ondelete='CASCADE'), nullable=False)
    page_id = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    snapshot = Column(JSON, nullable=False)
    created_at = Column(BigInteger, nullable=False)

    __table_args__ = (Index('ix_note_history_note_id_page_id_created_at', 'note_id', 'page_id', 'created_at'),)


PROPERTY_TYPES = ('text', 'list', 'number', 'checkbox', 'date', 'datetime')


def merge_note_meta(meta: dict | None, changes: dict | None) -> dict:
    """Merge top-level keys; properties merge per name so concurrent edits to different properties both land."""
    meta, changes = meta or {}, changes or {}
    merged = {**meta, **changes}
    if isinstance(changes.get('properties'), dict):
        properties = {**(meta.get('properties') or {}), **changes['properties']}
        for name, value in properties.items():
            if value is not None and (not isinstance(value, dict) or value.get('type') not in PROPERTY_TYPES):
                raise ValueError(f'Property "{name}" needs a type: {", ".join(PROPERTY_TYPES)}')
        merged['properties'] = {name: value for name, value in properties.items() if value is not None}
    return merged


def get_note_properties(meta: dict | None) -> dict[str, dict]:
    """The note's properties without the malformed ones."""
    properties = (meta or {}).get('properties')
    if not isinstance(properties, dict):
        return {}
    return {
        name: value
        for name, value in properties.items()
        if isinstance(value, dict) and value.get('type') in PROPERTY_TYPES
    }


def get_note_aliases(meta: dict | None) -> list[str]:
    aliases = get_note_properties(meta).get('aliases', {}).get('value')
    return [alias for alias in aliases if isinstance(alias, str)] if isinstance(aliases, list) else []


# Forms


class NoteForm(BaseModel):
    title: str
    data: Optional[dict] = None
    meta: Optional[dict] = None
    folder_id: Optional[str] = None
    access_grants: Optional[list[dict]] = None

    @field_validator('data', mode='before')
    @classmethod
    def sanitize_data(cls, data):
        if isinstance(data, dict) and 'pages' in data:
            raise ValueError('Create pages using page operations')
        return sanitize_incoming_data(data)


class NoteUpdateForm(BaseModel):
    title: Optional[str] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None
    page_id: Optional[str] = None
    page_revision: Optional[int] = None
    page_generation: Optional[int] = None
    page_operation: Optional[NotePageOperation] = None

    @field_validator('data', mode='before')
    @classmethod
    def sanitize_data(cls, data):
        return sanitize_incoming_data(data)


class NoteUserResponse(NoteModel):
    user: Optional[UserResponse] = None
    # The note's tags as list rows show them: id, name and color.
    tags: list[dict] = Field(default_factory=list)


class NoteItemResponse(BaseModel):
    id: str
    title: str
    data: Optional[dict]
    is_pinned: Optional[bool] = False
    updated_at: int
    created_at: int
    user: Optional[UserResponse] = None


class NoteListResponse(BaseModel):
    items: list[NoteUserResponse]
    total: int


class NoteTable:
    async def _get_access_grants(self, note_id: str, db: Optional[AsyncSession] = None) -> list[AccessGrantModel]:
        return await AccessGrants.get_grants_by_resource('note', note_id, db=db)

    async def _to_note_model(
        self,
        note: Note,
        access_grants: Optional[list[AccessGrantModel]] = None,
        db: Optional[AsyncSession] = None,
    ) -> NoteModel:
        # We exclude access_grants to inject them
        note_model = NoteModel.model_validate(note)
        note_model.data = normalize_pages(note_model.data, note_model.title)
        note_model.access_grants = (
            access_grants if access_grants is not None else await self._get_access_grants(note_model.id, db=db)
        )
        return note_model

    def _has_permission(self, db, query, filter: dict, permission: str = 'read'):
        from open_webui.utils.access_control.folders import accessible_folder_ids

        user_id = filter.get('user_id')
        group_ids = filter.get('group_ids', [])
        if not user_id:
            return AccessGrants.has_permission_filter(
                db=db,
                query=query,
                DocumentModel=Note,
                filter=filter,
                resource_type='note',
                permission=permission,
            )

        def allowed(permission):
            return or_(
                AccessGrants.has_grant_expression(user_id, 'note', Note.id, permission, group_ids),
                and_(
                    Note.folder_id.is_not(None),
                    Note.folder_id.in_(accessible_folder_ids(user_id, group_ids, permission)),
                ),
            )

        if permission == 'read_only':
            return query.filter(Note.user_id != user_id, allowed('read'), ~allowed('write'))
        return query.filter(or_(Note.user_id == user_id, allowed(permission)))

    async def insert_new_note(
        self, user_id: str, form_data: NoteForm, db: Optional[AsyncSession] = None
    ) -> Optional[NoteModel]:
        async with get_async_db_context(db) as db:
            note = NoteModel(
                **{
                    'id': str(uuid.uuid4()),
                    'user_id': user_id,
                    **form_data.model_dump(exclude={'access_grants'}),
                    'created_at': int(time.time_ns()),
                    'updated_at': int(time.time_ns()),
                    'access_grants': [],
                }
            )

            note.data = normalize_pages(note.data, note.title)
            inline_tags = page_tags(note.data)
            note.data['inline_tags'] = sorted(inline_tags)
            new_note = Note(**note.model_dump(exclude={'access_grants', 'is_pinned'}))

            db.add(new_note)
            await self._index_links(note.id, note.data, db)
            await db.commit()
            await AccessGrants.set_access_grants('note', note.id, form_data.access_grants, db=db)
            for name in inline_tags.values():
                await Tags.add_tag_to_resource('note', note.id, name, user_id, db=db)
            return await self._to_note_model(new_note, db=db)

    async def get_notes(self, skip: int = 0, limit: int = 50, db: Optional[AsyncSession] = None) -> list[NoteModel]:
        async with get_async_db_context(db) as db:
            stmt = select(Note).order_by(Note.updated_at.desc())
            if skip is not None:
                stmt = stmt.offset(skip)
            if limit is not None:
                stmt = stmt.limit(limit)
            result = await db.execute(stmt)
            notes = result.scalars().all()
            note_ids = [note.id for note in notes]
            grants_map = await AccessGrants.get_grants_by_resources('note', note_ids, db=db)
            return [await self._to_note_model(note, access_grants=grants_map.get(note.id, []), db=db) for note in notes]

    async def search_notes(
        self,
        user_id: str,
        filter: dict = {},
        skip: int = 0,
        limit: int = 30,
        db: Optional[AsyncSession] = None,
    ) -> NoteListResponse:
        async with get_async_db_context(db) as db:
            stmt = select(Note, User).outerjoin(User, User.id == Note.user_id)
            if filter:
                query_key, operators = parse_search_operators(filter.get('query') or '')
                for key, value in limit_search_terms(operators):
                    if key == 'tag':
                        # Nested tags: tag:project also finds project/alpha, as in Obsidian.
                        tag_id = get_tag_id(value)
                        tagged = select(ResourceTag.resource_id).where(
                            ResourceTag.resource_type == 'note',
                            or_(
                                ResourceTag.tag_id == tag_id,
                                ResourceTag.tag_id.startswith(f'{tag_id}/', autoescape=True),
                            ),
                        )
                        stmt = stmt.filter(Note.id.in_(tagged))
                    elif key == 'folder':
                        from open_webui.models.folders import Folder

                        stmt = stmt.filter(
                            Note.folder_id.in_(select(Folder.id).where(func.lower(Folder.name) == value.lower()))
                        )
                    else:
                        property_value = Note.meta['properties'][key]['value'].as_string()
                        if db.bind.dialect.name == 'sqlite':
                            # SQLite's json_extract returns JSON true and false as 1 and 0.
                            json_type = func.json_type(Note.meta['properties'][key], '$.value')
                            property_value = case((json_type.in_(['true', 'false']), json_type), else_=property_value)
                        stmt = stmt.filter(
                            property_value.icontains(value, autoescape=True) if value else property_value.is_not(None)
                        )
                if query_key:
                    # Split query into individual words and normalize each
                    # (strip hyphens so "todo" matches "to-do").
                    # All words must match somewhere in title OR content (AND semantics).
                    search_words = query_key.split()
                    normalized_words = [w.replace('-', '') for w in search_words if w.replace('-', '')]
                    for word in limit_search_terms(normalized_words):
                        stmt = stmt.filter(
                            or_(
                                func.replace(func.replace(Note.title, '-', ''), ' ', '').icontains(
                                    word, autoescape=True
                                ),
                                func.replace(
                                    func.replace(
                                        func.coalesce(
                                            Note.data['search_text'].as_string(), Note.data['content']['md'].as_string()
                                        ),
                                        '-',
                                        '',
                                    ),
                                    ' ',
                                    '',
                                ).icontains(word, autoescape=True),
                            )
                        )

                # 'none' means untagged, as in a folder's chat list.
                if filter.get('tag_ids'):
                    stmt = stmt.filter(resource_tag_filter('note', Note.id, filter['tag_ids']))

                if filter.get('folder_id'):
                    from open_webui.utils.access_control.folders import resource_folder_filter

                    stmt = stmt.filter(
                        await resource_folder_filter(Note.folder_id, filter['folder_id'], user_id, db=db)
                    )

                if filter.get('start_timestamp'):
                    stmt = stmt.filter(Note.updated_at >= filter['start_timestamp'])
                if filter.get('end_timestamp'):
                    stmt = stmt.filter(Note.updated_at <= filter['end_timestamp'])

                view_option = filter.get('view_option')
                if view_option == 'created':
                    stmt = stmt.filter(Note.user_id == user_id)
                elif view_option == 'shared':
                    stmt = stmt.filter(Note.user_id != user_id)

                if filter.get('owner_ids'):
                    stmt = stmt.filter(Note.user_id.in_(filter['owner_ids']))

                # Apply access control filtering
                if 'permission' in filter:
                    permission = filter['permission']
                else:
                    permission = 'write'

                stmt = self._has_permission(
                    db,
                    stmt,
                    filter,
                    permission=permission,
                )

                order_by = filter.get('order_by')
                direction = filter.get('direction')

                if order_by == 'name':
                    if direction == 'asc':
                        stmt = stmt.order_by(Note.title.asc())
                    else:
                        stmt = stmt.order_by(Note.title.desc())
                elif order_by == 'created_at':
                    if direction == 'asc':
                        stmt = stmt.order_by(Note.created_at.asc())
                    else:
                        stmt = stmt.order_by(Note.created_at.desc())
                elif order_by == 'updated_at':
                    if direction == 'asc':
                        stmt = stmt.order_by(Note.updated_at.asc())
                    else:
                        stmt = stmt.order_by(Note.updated_at.desc())
                else:
                    stmt = stmt.order_by(Note.updated_at.desc())

            else:
                stmt = stmt.order_by(Note.updated_at.desc())

            stmt = stmt.order_by(Note.id)

            # Count BEFORE pagination
            count_result = await db.execute(select(func.count()).select_from(stmt.subquery()))
            total = count_result.scalar()

            if skip:
                stmt = stmt.offset(skip)
            if limit:
                stmt = stmt.limit(limit)

            result = await db.execute(stmt)
            items = result.all()

            note_ids = [note.id for note, _ in items]
            grants_map = await AccessGrants.get_grants_by_resources('note', note_ids, db=db)
            tags = await Tags.get_tags_by_resources('note', note_ids, db=db)

            notes = []
            for note, user in items:
                note_model = NoteModel.model_validate(note)
                data = note_model.data or {}
                # Previews need only page text, and editor JSON and old versions are slow to copy.
                note_model.data = normalize_pages(
                    {
                        **data,
                        'content': {**(data.get('content') or {}), 'json': None},
                        'versions': None,
                        'pages': [
                            {**page, 'content': {**page['content'], 'json': None}, 'versions': None}
                            for page in data.get('pages') or []
                        ],
                    },
                    note_model.title,
                )
                note_model.access_grants = grants_map.get(note.id, [])
                notes.append(
                    NoteUserResponse(
                        **note_model.model_dump(),
                        user=(UserResponse(**UserModel.model_validate(user).model_dump()) if user else None),
                        tags=tags.get(note.id, []),
                    )
                )

            return NoteListResponse(items=notes, total=total)

    async def get_notes_by_user_id(
        self,
        user_id: str,
        permission: str = 'read',
        skip: int = 0,
        limit: int = 50,
        db: Optional[AsyncSession] = None,
    ) -> list[NoteModel]:
        async with get_async_db_context(db) as db:
            user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)
            user_group_ids = [group.id for group in user_groups]

            stmt = select(Note).order_by(Note.updated_at.desc(), Note.id)
            stmt = self._has_permission(db, stmt, {'user_id': user_id, 'group_ids': user_group_ids}, permission)

            if skip is not None:
                stmt = stmt.offset(skip)
            if limit is not None:
                stmt = stmt.limit(limit)

            result = await db.execute(stmt)
            notes = result.scalars().all()
            note_ids = [note.id for note in notes]
            grants_map = await AccessGrants.get_grants_by_resources('note', note_ids, db=db)
            return [await self._to_note_model(note, access_grants=grants_map.get(note.id, []), db=db) for note in notes]

    async def get_note_by_id(self, id: str, db: Optional[AsyncSession] = None) -> Optional[NoteModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Note).filter(Note.id == id).execution_options(populate_existing=True))
            note = result.scalars().first()
            if not note:
                return None
            note_model = await self._to_note_model(note, db=db)
            for page in note_model.data['pages']:
                content = page['content']
                if not isinstance(content.get('json'), dict) and 'file_ids' not in content:
                    content['file_ids'] = [file['id'] for file in get_content_files(content)]
            return note_model

    async def get_note_ids_by_file_id(self, file_id: str, owner_id: str, db: AsyncSession | None = None) -> list[str]:
        """Find current file attachments in notes owned by the file owner."""
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(Note.id, Note.data).filter(
                    Note.user_id == owner_id,
                    cast(Note.data, Text).like(f'%{file_id}%'),
                )
            )
            # The text filter only narrows candidates; authorization needs an exact attachment.
            return [
                note_id
                for note_id, data in result.all()
                if isinstance(data, dict)
                and any(
                    isinstance(item, dict) and item.get('type') == 'file' and item.get('id') == file_id
                    for item in get_note_files(data)
                )
            ]

    async def update_note_by_id(
        self, id: str, form_data: NoteUpdateForm, db: Optional[AsyncSession] = None
    ) -> Optional[NoteModel]:
        changes = form_data.model_dump(exclude_unset=True)
        incoming = changes.get('data') or {}
        if 'pages' in incoming or 'pages_revision' in incoming:
            raise ValueError('Use page operations instead of replacing all pages')
        async with get_async_db_context(db) as db:
            # CAS protects the entire JSON from writers on other pages and other workers.
            for _ in range(8):
                result = await db.execute(select(Note).where(Note.id == id).execution_options(populate_existing=True))
                note = result.scalars().first()
                if not note:
                    return None
                previous_updated_at = note.updated_at
                data = normalize_pages(sanitize_note_data(note.data), note.title)
                if form_data.page_operation:
                    data = apply_page_operation(data, form_data.page_operation)
                if any(key in incoming for key in ('content', 'files')):
                    data = update_page_content(
                        data,
                        form_data.page_id or ('main' if 'content' not in incoming else None),
                        incoming,
                        form_data.page_generation,
                        form_data.page_revision,
                    )
                data = normalize_pages(
                    {**data, **{k: v for k, v in incoming.items() if k not in ('content', 'files')}},
                    changes.get('title', note.title),
                )
                added_tags, removed_tags = [], []
                if 'content' in incoming:
                    # Text adds a tag the note lacks and removes only tags text added, never ones added by hand.
                    text_tags = page_tags(data)
                    previous_inline = set(data.get('inline_tags') or [])
                    existing = {tag.id for tag in await Tags.get_tags_by_resource('note', id, db=db)}
                    added_tags = [name for tag_id, name in text_tags.items() if tag_id not in existing]
                    removed_tags = [tag_id for tag_id in previous_inline if tag_id not in text_tags]
                    data['inline_tags'] = sorted(
                        (previous_inline & text_tags.keys()) | {get_tag_id(name) for name in added_tags}
                    )
                values = {'data': data, 'updated_at': max(time.time_ns(), (previous_updated_at or 0) + 1)}
                if 'title' in changes:
                    values['title'] = changes['title']
                if 'meta' in changes:
                    values['meta'] = merge_note_meta(note.meta, changes['meta'])
                result = await db.execute(
                    update(Note)
                    .where(Note.id == id, Note.updated_at == previous_updated_at)
                    .values(**values)
                    .execution_options(synchronize_session=False)
                )
                if result.rowcount:
                    if 'content' in incoming and form_data.page_generation is None:
                        # An external replacement ends the page's editing history: keep what it replaces.
                        previous = normalize_pages(sanitize_note_data(note.data), note.title)
                        page_id = form_data.page_id or (
                            previous['pages'][0]['id'] if len(previous['pages']) == 1 else None
                        )
                        replaced = next((p for p in previous['pages'] if p['id'] == page_id), None)
                        if replaced:
                            await self._insert_history(id, replaced, db)
                    if 'content' in incoming or form_data.page_operation:
                        await self._index_links(id, data, db)
                    await db.commit()
                    for name in added_tags:
                        await Tags.add_tag_to_resource('note', id, name, note.user_id, db=db)
                    for tag_id in removed_tags:
                        await Tags.remove_tag_from_resource('note', id, tag_id, note.user_id, db=db)
                    return await self.get_note_by_id(id, db=db)
                await db.rollback()
            raise NotePageConflict('Note changed while saving. Please try again')

    async def toggle_note_pinned_by_id(
        self, id: str, user_id: str, db: Optional[AsyncSession] = None
    ) -> Optional[NoteModel]:
        try:
            async with get_async_db_context(db) as db:
                result = await db.execute(select(Note).filter(Note.id == id))
                note = result.scalars().first()
                if not note:
                    return None

                if not await Pins.delete_pin(user_id, 'note', id, db=db):
                    await Pins.insert_pin(user_id, 'note', id, db=db)
                return await self._to_note_model(note, db=db)
        except Exception:
            return None

    async def get_pinned_notes_by_user_id(
        self,
        user_id: str,
        filter: dict,
        permission: str = 'read',
        db: Optional[AsyncSession] = None,
    ) -> list[NoteModel]:
        async with get_async_db_context(db) as db:
            stmt = (
                select(Note)
                .join(ResourcePin, and_(ResourcePin.resource_type == 'note', ResourcePin.resource_id == Note.id))
                .filter(ResourcePin.user_id == user_id)
                .order_by(ResourcePin.created_at.desc())
            )
            stmt = self._has_permission(db, stmt, filter, permission)

            result = await db.execute(stmt)
            notes = result.scalars().all()
            note_ids = [note.id for note in notes]
            grants_map = await AccessGrants.get_grants_by_resources('note', note_ids, db=db)
            return [await self._to_note_model(note, access_grants=grants_map.get(note.id, []), db=db) for note in notes]

    async def delete_note_by_id(self, id: str, db: Optional[AsyncSession] = None) -> bool:
        try:
            async with get_async_db_context(db) as db:
                await AccessGrants.revoke_all_access('note', id, db=db)
                recipients = await delete_resource_comments('note', [id], db=db)
                await delete_resource_tags('note', [id], db)
                await delete_resource_pins('note', [id], db)
                await db.execute(delete(NoteLink).filter(NoteLink.source_note_id == id))
                await db.execute(delete(NoteHistory).filter(NoteHistory.note_id == id))
                await db.execute(delete(Note).filter(Note.id == id))
                await db.commit()
                await emit_changes(recipients)
                return True
        except Exception:
            return False

    async def get_notes_by_folder_id_and_user_id(
        self, folder_id: str, user_id: str, db: Optional[AsyncSession] = None
    ) -> list[NoteModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Note).filter_by(folder_id=folder_id, user_id=user_id))
            return [await self._to_note_model(note, db=db) for note in result.scalars().all()]

    async def update_note_folder_id_by_id(
        self, id: str, folder_id: Optional[str], db: Optional[AsyncSession] = None
    ) -> Optional[NoteModel]:
        async with get_async_db_context(db) as db:
            await db.execute(update(Note).filter_by(id=id).values(folder_id=folder_id))
            await db.commit()
            return await self.get_note_by_id(id, db=db)

    async def move_notes_by_folder_id(
        self, folder_id: str, new_folder_id: Optional[str], db: Optional[AsyncSession] = None
    ) -> None:
        async with get_async_db_context(db) as db:
            await db.execute(update(Note).filter_by(folder_id=folder_id).values(folder_id=new_folder_id))
            await db.commit()

    async def get_tag_counts(
        self, user_id: str, filter: dict, permission: str = 'write', db: Optional[AsyncSession] = None
    ) -> list[dict]:
        """Tags on the notes a list shows, with how many notes carry each, for its tag filter."""
        async with get_async_db_context(db) as db:
            note_ids = self._has_permission(db, select(Note.id), filter, permission=permission)
            if filter.get('folder_id'):
                from open_webui.utils.access_control.folders import resource_folder_filter

                note_ids = note_ids.filter(
                    await resource_folder_filter(Note.folder_id, filter['folder_id'], user_id, db=db)
                )
            return await Tags.get_tag_counts('note', note_ids, db=db)

    async def get_owners(
        self, filter: dict, permission: str = 'write', db: Optional[AsyncSession] = None
    ) -> list[dict]:
        """Who owns the notes a list shows, for its owner filter."""
        async with get_async_db_context(db) as db:
            note_ids = self._has_permission(db, select(Note.id), filter, permission=permission)
            result = await db.execute(
                select(User.id, User.name)
                .where(User.id.in_(select(Note.user_id).where(Note.id.in_(note_ids))))
                .order_by(func.lower(User.name))
            )
            return [dict(row) for row in result.mappings()]

    async def get_pinned_note_ids(self, user_id: str, db: Optional[AsyncSession] = None) -> list[str]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(ResourcePin.resource_id).filter_by(user_id=user_id, resource_type='note'))
            return result.scalars().all()

    async def _index_links(self, note_id: str, data: dict, db: AsyncSession) -> None:
        """Rewrite the note's rows in note_link from its pages. The caller commits."""
        await db.execute(delete(NoteLink).where(NoteLink.source_note_id == note_id))
        now = time.time_ns()
        for page in data['pages']:
            for link in get_content_links(page['content']):
                db.add(
                    NoteLink(
                        id=str(uuid.uuid4()), source_note_id=note_id, source_page_id=page['id'], created_at=now, **link
                    )
                )

    async def _insert_history(self, note_id: str, page: dict, db: AsyncSession) -> None:
        """Keep the page's content unless it is empty or already the latest snapshot. The caller commits."""
        content = page.get('content') or {}
        if not (content.get('md') or '').strip() and not content.get('json'):
            return
        latest = await db.execute(
            select(NoteHistory.snapshot)
            .where(NoteHistory.note_id == note_id, NoteHistory.page_id == page['id'])
            .order_by(NoteHistory.created_at.desc())
            .limit(1)
        )
        if latest.scalar() == content:
            return
        db.add(
            NoteHistory(
                id=str(uuid.uuid4()),
                note_id=note_id,
                page_id=page['id'],
                title=page['title'],
                snapshot=deepcopy(content),
                created_at=time.time_ns(),
            )
        )

    async def insert_history_for_document(self, document_id: str) -> None:
        """Called when a page's last editor leaves its collaborative document."""
        async with get_async_db_context() as db:
            note = (await db.execute(select(Note).where(Note.id == document_id.split(':')[1]))).scalars().first()
            if not note:
                return
            try:
                page = document_page(normalize_pages(sanitize_note_data(note.data), note.title), document_id)
            except ValueError:
                return
            await self._insert_history(note.id, page, db)
            await db.commit()

    async def get_history(self, note_id: str, page_id: str, db: Optional[AsyncSession] = None) -> list[dict]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(NoteHistory.id, NoteHistory.title, NoteHistory.created_at)
                .where(NoteHistory.note_id == note_id, NoteHistory.page_id == page_id)
                .order_by(NoteHistory.created_at.desc())
            )
            return [dict(row) for row in result.mappings()]

    async def get_history_by_id(
        self, note_id: str, history_id: str, db: Optional[AsyncSession] = None
    ) -> Optional[dict]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(NoteHistory).where(NoteHistory.id == history_id, NoteHistory.note_id == note_id)
            )
            history = result.scalars().first()
            if not history:
                return None
            return {
                'id': history.id,
                'page_id': history.page_id,
                'title': history.title,
                'snapshot': history.snapshot,
                'created_at': history.created_at,
            }

    async def get_backlinks(
        self, note_id: str, page_id: Optional[str], filter: dict, db: Optional[AsyncSession] = None
    ) -> list[dict]:
        """Links into the page (or, on the first page, into the whole note) from notes the user can read."""
        async with get_async_db_context(db) as db:
            readable = self._has_permission(db, select(Note.id), filter, permission='read')
            stmt = (
                select(
                    NoteLink.source_note_id,
                    NoteLink.source_page_id,
                    NoteLink.source_block_id,
                    NoteLink.target_page_id,
                    NoteLink.target_block_id,
                    NoteLink.kind,
                    func.substr(NoteLink.context, 1, MAX_LINK_CONTEXT_LENGTH).label('context'),
                )
                .join(Note, Note.id == NoteLink.source_note_id)
                .where(NoteLink.target_note_id == note_id, NoteLink.source_note_id.in_(readable))
                .order_by(Note.updated_at.desc(), NoteLink.created_at)
            )
            if page_id:
                pages = normalize_pages((await db.execute(select(Note.data).where(Note.id == note_id))).scalar())[
                    'pages'
                ]
                targets = [NoteLink.target_page_id == page_id]
                if pages[0]['id'] == page_id:
                    targets.append(NoteLink.target_page_id.is_(None))
                stmt = stmt.where(or_(*targets))
            links = (await db.execute(stmt)).all()
            notes = await db.execute(
                select(Note.id, func.substr(Note.title, 1, MAX_LINK_CONTEXT_LENGTH), Note.data).where(
                    Note.id.in_(stmt.with_only_columns(NoteLink.source_note_id).order_by(None))
                )
            )
            sources = {id: (title, page_paths(normalize_pages(data, title)['pages'])) for id, title, data in notes}
            rows = []
            for link in links:
                if link.source_note_id not in sources:
                    continue
                title, paths = sources[link.source_note_id]
                rows.append(
                    {
                        'note_id': link.source_note_id,
                        'note_title': title,
                        'page_id': link.source_page_id,
                        'page_title': paths.get(link.source_page_id),
                        'block_id': link.source_block_id,
                        'target_page_id': link.target_page_id,
                        'target_block_id': link.target_block_id,
                        'kind': link.kind,
                        'context': link.context,
                    }
                )
            return rows

    async def get_graph(self, filter: dict, db: Optional[AsyncSession] = None) -> dict:
        """Every page the user can read, with the links between them and each note's tags."""
        async with get_async_db_context(db) as db:
            readable = self._has_permission(db, select(Note.id), filter, permission='read')
            notes = (
                await db.execute(select(Note.id, Note.title, Note.data, Note.meta).where(Note.id.in_(readable)))
            ).all()
            note_ids = [id for id, _, _, _ in notes]
            tags = await Tags.get_tags_by_resources('note', note_ids, db=db)
            links = (
                await db.execute(
                    select(
                        NoteLink.source_note_id,
                        NoteLink.source_page_id,
                        NoteLink.target_note_id,
                        NoteLink.target_page_id,
                        NoteLink.kind,
                    ).where(NoteLink.source_note_id.in_(readable))
                )
            ).mappings()
            return {
                'notes': [
                    {
                        'id': id,
                        'title': title,
                        'pages': [
                            {'id': page['id'], 'title': page['title'], 'parent_id': page.get('parent_id')}
                            for page in normalize_pages(data, title)['pages']
                        ],
                        'tags': [tag['name'] for tag in tags.get(id, [])],
                        'aliases': get_note_aliases(meta),
                        'property_types': {name: value['type'] for name, value in get_note_properties(meta).items()},
                    }
                    for id, title, data, meta in notes
                ],
                'links': [dict(link) for link in links],
            }


Notes = NoteTable()
