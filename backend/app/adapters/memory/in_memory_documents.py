from __future__ import annotations

from dataclasses import replace
from typing import Literal

from app.domain.documents import Document, DocumentJob, DocumentStatus, is_valid_id
from app.domain.exceptions import DocumentBusyError, DocumentNotFoundError
from app.ports.document_store import DocumentStorePort


class InMemoryDocuments(DocumentStorePort):
    def __init__(self) -> None:
        self._docs: dict[str, Document] = {}

    async def submit(self, job: DocumentJob) -> None:
        self._docs[job.id] = Document(job.id, job.title, DocumentStatus.QUEUED, job.created)

    async def all(self) -> tuple[Document, ...]:
        return tuple(sorted(self._docs.values(), key=lambda d: d.created, reverse=True))

    async def file(self, doc_id: str, name: Literal["index.html", "documento.pdf"]) -> bytes:
        doc = self._get(doc_id)
        if doc.status is not DocumentStatus.READY or (name == "documento.pdf" and not doc.has_pdf):
            raise DocumentNotFoundError(f"No {name} for {doc_id}")
        return b"<html></html>" if name == "index.html" else b"%PDF"

    async def delete(self, doc_id: str) -> None:
        if self._get(doc_id).status is DocumentStatus.WORKING:
            raise DocumentBusyError(f"Document {doc_id} is being written")
        del self._docs[doc_id]

    async def mark_announced(self, doc_id: str) -> None:
        self._docs[doc_id] = replace(self._get(doc_id), announced=True)

    def set_status(
        self, doc_id: str, status: DocumentStatus, reason: str = "", pdf: bool = False
    ) -> None:
        self._docs[doc_id] = replace(self._get(doc_id), status=status, reason=reason, has_pdf=pdf)

    def _get(self, doc_id: str) -> Document:
        doc = self._docs.get(doc_id) if is_valid_id(doc_id) else None
        if doc is None:
            raise DocumentNotFoundError(f"Unknown document: {doc_id!r}")
        return doc
