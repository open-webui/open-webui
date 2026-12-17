import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any

from pydantic import BaseModel, Field


class Document(BaseModel):
    page_content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class BaseLoader:
    def lazy_load(self) -> Iterator[Document]:
        raise NotImplementedError(f'{self.__class__.__name__} does not implement lazy_load()')

    def load(self) -> list[Document]:
        return list(self.lazy_load())

    async def alazy_load(self) -> AsyncIterator[Document]:
        for document in await asyncio.to_thread(self.load):
            yield document

    async def aload(self) -> list[Document]:
        return [document async for document in self.alazy_load()]
