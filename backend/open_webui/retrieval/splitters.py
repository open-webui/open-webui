from __future__ import annotations

import codecs
import copy
import re
from collections import deque
from collections.abc import Callable, Collection, Iterable
from typing import Any, Literal

import tiktoken
from open_webui.retrieval.loaders.base import Document

_CODE_FENCE_RE = re.compile(r'^(`{3,}|~{3,})')


class RecursiveCharacterTextSplitter:
    _separators: tuple[str, ...] = ('\n\n', '\n', ' ', '')

    def __init__(
        self,
        chunk_size: int = 4000,
        chunk_overlap: int = 200,
        length_function: Callable[[str], int] = len,
        add_start_index: bool = False,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError(f'chunk_size must be > 0, got {chunk_size}')
        if chunk_overlap < 0:
            raise ValueError(f'chunk_overlap must be >= 0, got {chunk_overlap}')
        if chunk_overlap > chunk_size:
            raise ValueError(f'chunk_overlap ({chunk_overlap}) must be <= chunk_size ({chunk_size})')
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.length_function = length_function
        self.add_start_index = add_start_index

    def split_documents(self, documents: Iterable[Document]) -> list[Document]:
        split_docs: list[Document] = []
        for doc in documents:
            text = doc.page_content
            index = -1
            previous_chunk = ''
            for chunk in self._split_text(text, self._separators):
                metadata = copy.deepcopy(doc.metadata)
                if self.add_start_index:
                    min_offset = index + 1 if previous_chunk.startswith(chunk) else max(0, index)
                    if index >= 0 and (self.length_function is len or self.chunk_overlap == 0):
                        offset = max(min_offset, index + len(previous_chunk) - self.chunk_overlap)
                    else:
                        offset = min_offset
                    found = text.find(chunk, offset)
                    if found == -1 and offset > min_offset:
                        found = text.find(chunk, min_offset)
                    metadata['start_index'] = found
                    if found != -1:
                        index = found
                    previous_chunk = chunk
                split_docs.append(Document(page_content=chunk, metadata=metadata))
        return split_docs

    def _merge_splits(self, splits: Iterable[tuple[str, int]]) -> list[str]:
        docs: list[str] = []
        current_doc: deque[tuple[str, int]] = deque()
        total = 0

        for piece, piece_len in splits:
            if total + piece_len > self.chunk_size and current_doc:
                doc = ''.join(part for part, _ in current_doc).strip()
                if doc:
                    docs.append(doc)
                while total > self.chunk_overlap or (total + piece_len > self.chunk_size and total > 0):
                    _, popped_len = current_doc.popleft()
                    total -= popped_len
            current_doc.append((piece, piece_len))
            total += piece_len

        doc = ''.join(part for part, _ in current_doc).strip()
        if doc:
            docs.append(doc)
        return docs

    def _split_text(self, text: str, separators: tuple[str, ...]) -> list[str]:
        final_chunks: list[str] = []
        separator = separators[-1]
        new_separators: tuple[str, ...] = ()
        for idx, candidate in enumerate(separators):
            if not candidate:
                separator = candidate
                break
            if candidate in text:
                separator = candidate
                new_separators = separators[idx + 1 :]
                break

        if separator:
            parts = text.split(separator)
            splits = [part for part in (parts[0], *(separator + part for part in parts[1:])) if part]
        else:
            splits = list(text)
        good_splits: list[tuple[str, int]] = []

        for piece in splits:
            piece_len = self.length_function(piece)
            if piece_len < self.chunk_size:
                good_splits.append((piece, piece_len))
            else:
                if good_splits:
                    final_chunks.extend(self._merge_splits(good_splits))
                    good_splits = []
                if not new_separators:
                    final_chunks.append(piece)
                else:
                    final_chunks.extend(self._split_text(piece, new_separators))

        if good_splits:
            final_chunks.extend(self._merge_splits(good_splits))
        return final_chunks


class TokenTextSplitter:
    def __init__(
        self,
        encoding_name: str = 'gpt2',
        chunk_size: int = 4000,
        chunk_overlap: int = 200,
        add_start_index: bool = False,
        disallowed_special: Literal['all'] | Collection[str] = 'all',
    ) -> None:
        if chunk_size <= 0:
            raise ValueError(f'chunk_size must be > 0, got {chunk_size}')
        if chunk_overlap < 0:
            raise ValueError(f'chunk_overlap must be >= 0, got {chunk_overlap}')
        if chunk_overlap >= chunk_size:
            raise ValueError(f'chunk_overlap ({chunk_overlap}) must be < chunk_size ({chunk_size})')
        self.tokenizer = tiktoken.get_encoding(encoding_name)
        self.disallowed_special = disallowed_special
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.add_start_index = add_start_index

    def _split_with_offsets(self, text: str) -> list[tuple[str, int]]:
        input_ids = self.tokenizer.encode(text, disallowed_special=self.disallowed_special)
        splits: list[tuple[str, int]] = []
        step = self.chunk_size - self.chunk_overlap
        decoder = codecs.getincrementaldecoder('utf-8')(errors='replace') if self.add_start_index else None
        start_idx = 0
        char_offset = 0
        while start_idx < len(input_ids):
            cur_idx = min(start_idx + self.chunk_size, len(input_ids))
            decoded = self.tokenizer.decode(input_ids[start_idx:cur_idx])
            if decoded:
                splits.append((decoded, char_offset))
            if cur_idx == len(input_ids):
                break
            if decoder is not None:
                step_bytes = self.tokenizer.decode_bytes(input_ids[start_idx : start_idx + step])
                char_offset += len(decoder.decode(step_bytes))
            start_idx += step
        return splits

    def split_documents(self, documents: Iterable[Document]) -> list[Document]:
        split_docs: list[Document] = []
        for doc in documents:
            for chunk, start_index in self._split_with_offsets(doc.page_content):
                metadata = copy.deepcopy(doc.metadata)
                if self.add_start_index:
                    metadata['start_index'] = start_index
                split_docs.append(Document(page_content=chunk, metadata=metadata))
        return split_docs


class MarkdownHeaderTextSplitter:
    def __init__(
        self,
        headers_to_split_on: list[tuple[str, str]],
        strip_headers: bool = True,
    ) -> None:
        self.headers_to_split_on = sorted(headers_to_split_on, key=lambda split: len(split[0]), reverse=True)
        self.strip_headers = strip_headers

    @staticmethod
    def _update_code_fence(stripped_line: str, opening_fence: str) -> str:
        if opening_fence:
            if len(stripped_line) >= len(opening_fence) and not stripped_line.strip(opening_fence[0]):
                return ''
            return opening_fence
        fence_match = _CODE_FENCE_RE.match(stripped_line)
        if not fence_match:
            return ''
        fence = fence_match.group(1)
        rest = stripped_line[len(fence) :]
        if fence[0] == '`':
            return '' if '`' in rest else fence
        return '' if fence in rest else fence

    @staticmethod
    def _push_header(
        header_stack: list[tuple[int, str]],
        initial_metadata: dict[str, str],
        sep: str,
        name: str,
        line: str,
    ) -> None:
        level = sep.count('#')
        while header_stack and header_stack[-1][0] >= level:
            _, popped_name = header_stack.pop()
            initial_metadata.pop(popped_name, None)
        header_stack.append((level, name))
        initial_metadata[name] = line[len(sep) :].strip()

    @staticmethod
    def _flush_content(
        lines_with_metadata: list[dict[str, Any]],
        current_content: list[str],
        current_metadata: dict[str, str],
    ) -> None:
        if current_content:
            lines_with_metadata.append(
                {
                    'content': '\n'.join(current_content),
                    'metadata': current_metadata.copy(),
                }
            )
            current_content.clear()

    def _match_header(self, line: str) -> tuple[str, str] | None:
        for sep, name in self.headers_to_split_on:
            if line.startswith(sep) and (len(line) == len(sep) or line[len(sep)] == ' '):
                return sep, name
        return None

    def _aggregate_lines(self, lines: list[dict[str, Any]]) -> list[Document]:
        chunks: list[dict[str, Any]] = []
        for line in lines:
            if chunks and chunks[-1]['metadata'] == line['metadata']:
                chunks[-1]['contents'].append(line['content'])
            elif (
                chunks
                and len(chunks[-1]['metadata']) < len(line['metadata'])
                and chunks[-1]['contents'][-1].split('\n')[-1].startswith('#')
                and not self.strip_headers
            ):
                chunks[-1]['contents'].append(line['content'])
                chunks[-1]['metadata'] = line['metadata']
            else:
                chunks.append({'contents': [line['content']], 'metadata': line['metadata']})

        return [Document(page_content='\n\n'.join(chunk['contents']), metadata=chunk['metadata']) for chunk in chunks]

    def split_text(self, text: str) -> list[Document]:
        lines_with_metadata: list[dict[str, Any]] = []
        current_content: list[str] = []
        current_metadata: dict[str, str] = {}
        header_stack: list[tuple[int, str]] = []
        initial_metadata: dict[str, str] = {}
        opening_fence = ''

        for line in text.split('\n'):
            stripped_line = ''.join(filter(str.isprintable, line.strip()))
            was_in_code_block = bool(opening_fence)
            opening_fence = self._update_code_fence(stripped_line, opening_fence)
            if was_in_code_block or opening_fence:
                current_content.append(line.rstrip('\r\n'))
                continue

            header = self._match_header(stripped_line)
            if header is not None:
                sep, name = header
                self._push_header(header_stack, initial_metadata, sep, name, stripped_line)
                self._flush_content(lines_with_metadata, current_content, current_metadata)
                if not self.strip_headers:
                    current_content.append(stripped_line)
            elif stripped_line:
                current_content.append(stripped_line)
            else:
                self._flush_content(lines_with_metadata, current_content, current_metadata)

            current_metadata = initial_metadata.copy()

        self._flush_content(lines_with_metadata, current_content, current_metadata)
        return self._aggregate_lines(lines_with_metadata)
