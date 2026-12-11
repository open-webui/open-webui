from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any

from pydantic import BaseModel, Field


class Document(BaseModel):
    page_content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class BaseLoader:
    def load(self) -> list[Document]:
        return list(self.lazy_load())

    async def aload(self) -> list[Document]:
        return [document async for document in self.alazy_load()]

    def lazy_load(self) -> Iterator[Document]:
        if type(self).load is not BaseLoader.load:
            return iter(self.load())
        raise NotImplementedError(f'{self.__class__.__name__} does not implement lazy_load()')

    async def alazy_load(self) -> AsyncIterator[Document]:
        iterator = await asyncio.to_thread(self.lazy_load)
        done = object()
        while True:
            document = await asyncio.to_thread(next, iterator, done)
            if document is done:
                break
            yield document
