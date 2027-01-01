"""Text splitters matching the langchain-text-splitters behaviour Open WebUI used before dropping LangChain."""

import copy
from collections import deque
from collections.abc import Callable, Collection, Iterable
from typing import Literal

import tiktoken
from open_webui.retrieval.loaders.base import Document

MAX_CHUNKS_PER_DOCUMENT = 50_000


class TextSplitter:
    def __init__(self, chunk_size: int = 4000, chunk_overlap: int = 200, add_start_index: bool = False) -> None:
        if chunk_size <= 0:
            raise ValueError(f'chunk_size must be > 0, got {chunk_size}')
        if chunk_overlap < 0:
            raise ValueError(f'chunk_overlap must be >= 0, got {chunk_overlap}')
        if chunk_overlap > chunk_size:
            raise ValueError(
                f'Got a larger chunk overlap ({chunk_overlap}) than chunk size ({chunk_size}), should be smaller.'
            )
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.add_start_index = add_start_index

    def split_text(self, text: str) -> list[str]:
        raise NotImplementedError

    def split_documents(self, documents: Iterable[Document]) -> list[Document]:
        split_docs = []
        for doc in documents:
            index = 0
            previous_chunk_len = 0
            for chunk in self.split_text(doc.page_content):
                metadata = copy.deepcopy(doc.metadata)
                if self.add_start_index:
                    index = doc.page_content.find(chunk, max(0, index + previous_chunk_len - self.chunk_overlap))
                    metadata['start_index'] = index
                    previous_chunk_len = len(chunk)
                split_docs.append(Document(page_content=chunk, metadata=metadata))
        return split_docs


class RecursiveCharacterTextSplitter(TextSplitter):
    separators = ('\n\n', '\n', ' ', '')

    def __init__(self, length_function: Callable[[str], int] = len, **kwargs) -> None:
        super().__init__(**kwargs)
        self.length_function = length_function

    def split_text(self, text: str) -> list[str]:
        return self._split_text(text, self.separators)

    def _split_text(self, text: str, separators: tuple[str, ...]) -> list[str]:
        separator = separators[-1]
        new_separators: tuple[str, ...] = ()
        for i, candidate in enumerate(separators):
            if not candidate or candidate in text:
                separator = candidate
                new_separators = separators[i + 1 :] if candidate else ()
                break

        # Each split keeps the separator that preceded it.
        if separator:
            first, *rest = text.split(separator)
            splits = [split for split in (first, *(separator + part for part in rest)) if split]
        elif self.length_function is len:
            step = max(1, self.chunk_size - self.chunk_overlap)
            chunks = []
            for start in range(0, len(text), step):
                if chunk := text[start : start + self.chunk_size].strip():
                    chunks.append(chunk)
                if start + self.chunk_size >= len(text):
                    break
            return chunks
        else:
            splits = list(text)

        final_chunks = []
        good_splits = []
        for split in splits:
            split_len = self.length_function(split)
            if split_len < self.chunk_size:
                good_splits.append((split, split_len))
                continue
            if good_splits:
                final_chunks.extend(self._merge_splits(good_splits))
                good_splits = []
            if new_separators:
                final_chunks.extend(self._split_text(split, new_separators))
            else:
                final_chunks.append(split)
        if good_splits:
            final_chunks.extend(self._merge_splits(good_splits))
        return final_chunks

    def _merge_splits(self, splits: list[tuple[str, int]]) -> list[str]:
        docs = []
        current = deque()
        total = 0
        for split, split_len in splits:
            if total + split_len > self.chunk_size and current:
                if doc := ''.join(part for part, _ in current).strip():
                    docs.append(doc)
                while total > self.chunk_overlap or (total + split_len > self.chunk_size and total > 0):
                    total -= current.popleft()[1]
            current.append((split, split_len))
            total += split_len
        if doc := ''.join(part for part, _ in current).strip():
            docs.append(doc)
        return docs


class TokenTextSplitter(TextSplitter):
    def __init__(
        self,
        encoding_name: str = 'gpt2',
        disallowed_special: Literal['all'] | Collection[str] = 'all',
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError('tokens_per_chunk must be greater than chunk_overlap')
        self.tokenizer = tiktoken.get_encoding(encoding_name)
        self.disallowed_special = disallowed_special

    def split_text(self, text: str) -> list[str]:
        input_ids = self.tokenizer.encode(text, disallowed_special=self.disallowed_special)
        splits = []
        start = 0
        while start < len(input_ids):
            end = min(start + self.chunk_size, len(input_ids))
            if decoded := self.tokenizer.decode(input_ids[start:end]):
                splits.append(decoded)
            if end == len(input_ids):
                break
            start += self.chunk_size - self.chunk_overlap
        return splits


class MarkdownHeaderTextSplitter:
    def __init__(self, headers_to_split_on: list[tuple[str, str]], strip_headers: bool = True) -> None:
        self.headers_to_split_on = sorted(headers_to_split_on, key=lambda header: len(header[0]), reverse=True)
        self.strip_headers = strip_headers

    def split_text(self, text: str) -> list[Document]:
        lines_with_metadata = []
        current_content = []
        current_metadata = {}
        header_stack = []
        initial_metadata = {}
        opening_fence = ''

        def flush():
            if current_content:
                lines_with_metadata.append({'content': '\n'.join(current_content), 'metadata': current_metadata.copy()})
                current_content.clear()

        for line in text.split('\n'):
            stripped_line = ''.join(filter(str.isprintable, line.strip()))

            if not opening_fence:
                if stripped_line.startswith('```') and stripped_line.count('```') == 1:
                    opening_fence = '```'
                elif stripped_line.startswith('~~~'):
                    opening_fence = '~~~'
            elif stripped_line.startswith(opening_fence):
                opening_fence = ''
            if opening_fence:
                current_content.append(stripped_line)
                continue

            for sep, name in self.headers_to_split_on:
                if stripped_line.startswith(sep) and (len(stripped_line) == len(sep) or stripped_line[len(sep)] == ' '):
                    level = sep.count('#')
                    while header_stack and header_stack[-1][0] >= level:
                        initial_metadata.pop(header_stack.pop()[1], None)
                    header_stack.append((level, name))
                    initial_metadata[name] = stripped_line[len(sep) :].strip()
                    flush()
                    if not self.strip_headers:
                        current_content.append(stripped_line)
                    break
            else:
                if stripped_line:
                    current_content.append(stripped_line)
                else:
                    flush()

            current_metadata = initial_metadata.copy()

        flush()
        return self._aggregate_lines(lines_with_metadata)

    def _aggregate_lines(self, lines: list[dict]) -> list[Document]:
        # Joins once per chunk; growing chunks with += is quadratic on large documents.
        chunks = []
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
                if len(chunks) >= MAX_CHUNKS_PER_DOCUMENT:
                    raise ValueError(f'Document exceeds maximum limit of {MAX_CHUNKS_PER_DOCUMENT} chunks')
                chunks.append({'contents': [line['content']], 'metadata': line['metadata']})
        return [Document(page_content='\n\n'.join(chunk['contents']), metadata=chunk['metadata']) for chunk in chunks]
