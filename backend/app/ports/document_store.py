from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.domain.documents import Document, DocumentJob


class DocumentStorePort(ABC):
    """Documents written by Claude Code on the host, shared through a folder."""

    @abstractmethod
    async def submit(self, job: DocumentJob) -> None:
        """Queue a job for the worker."""

    @abstractmethod
    async def all(self) -> tuple[Document, ...]:
        """Every document, newest first."""

    @abstractmethod
    async def file(self, doc_id: str, name: Literal["index.html", "documento.pdf"]) -> bytes:
        """The document's file; DocumentNotFoundError unless it is ready and the file exists."""

    @abstractmethod
    async def delete(self, doc_id: str) -> None:
        """Remove a queued, ready or failed document; DocumentBusyError while it is working."""

    @abstractmethod
    async def mark_announced(self, doc_id: str) -> None:
        """Record that Byte announced the document, so it is never announced twice."""
