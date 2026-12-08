from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, TypeVar, TypeVarTuple

from app.domain.documents import Document, DocumentJob, DocumentStatus, is_valid_id
from app.domain.exceptions import DocumentBusyError, DocumentError, DocumentNotFoundError
from app.ports.document_store import DocumentStorePort

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_T = TypeVar("_T")
_Args = TypeVarTuple("_Args")

_REASON_MAX = 120


class FileDocuments(DocumentStorePort):
    """The shared folder is the only state; markers written by the host worker give the status."""

    def __init__(self, root: Path) -> None:
        self._root = root

    async def submit(self, job: DocumentJob) -> None:
        await self._run(self._submit, job)

    async def all(self) -> tuple[Document, ...]:
        docs = await self._run(self._all)
        return tuple(sorted(docs, key=lambda d: d.created, reverse=True))

    async def file(self, doc_id: str, name: Literal["index.html", "documento.pdf"]) -> bytes:
        return await self._run(self._file, doc_id, name)

    async def delete(self, doc_id: str) -> None:
        await self._run(self._delete, doc_id)

    async def mark_announced(self, doc_id: str) -> None:
        await self._run(self._announce, doc_id)

    @staticmethod
    async def _run(fn: Callable[[*_Args], _T], *args: *_Args) -> _T:
        try:
            return await asyncio.to_thread(fn, *args)
        except OSError as exc:
            raise DocumentError("Documents folder unavailable") from exc

    def _dir(self, doc_id: str) -> Path:
        if not is_valid_id(doc_id):
            raise DocumentNotFoundError(f"Unknown document: {doc_id!r}")
        return self._root / doc_id

    def _submit(self, job: DocumentJob) -> None:
        inbox = self._root / "inbox"
        with contextlib.suppress(FileExistsError):
            inbox.mkdir()
            inbox.chmod(0o2770)  # mkdir's mode obeys the umask; the worker's group must move jobs
        body = {
            "id": job.id,
            "title": job.title,
            "request": job.request,
            "attachment": job.attachment,
            "created": job.created.isoformat(),
        }
        tmp = inbox / f".{job.id}.tmp"
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o660)
        os.replace(tmp, inbox / f"{job.id}.json")

    def _all(self) -> list[Document]:
        docs: list[Document] = []
        for entry in self._root.iterdir():
            if entry.name == "inbox":
                continue
            if entry.is_dir() and is_valid_id(entry.name):
                doc = self._read_taken(entry)
                if doc:
                    docs.append(doc)
        inbox = self._root / "inbox"
        if inbox.is_dir():
            for path in inbox.glob("*.json"):
                if is_valid_id(path.stem) and not (self._root / path.stem).exists():
                    doc = self._read_queued(path)
                    if doc:
                        docs.append(doc)
        return docs

    @staticmethod
    def _load(path: Path) -> dict[str, Any] | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            datetime.fromisoformat(raw["created"])
        except (ValueError, KeyError, TypeError, OSError):
            return None  # a half-written, vanished or unreadable job is skipped, not fatal
        return raw if isinstance(raw, dict) else None  # pyright: ignore[reportUnknownVariableType]

    def _read_queued(self, path: Path) -> Document | None:
        raw = self._load(path)
        if raw is None:
            return None
        return Document(
            path.stem,
            str(raw.get("title", "")),
            DocumentStatus.QUEUED,
            datetime.fromisoformat(raw["created"]),
        )

    def _read_taken(self, folder: Path) -> Document | None:
        raw = self._load(folder / "job.json")
        if raw is None:
            return None
        reason = ""
        if (folder / "done").exists():
            status = DocumentStatus.READY
        elif (folder / "failed").exists():
            status = DocumentStatus.FAILED
            reason = self._reason(folder / "failed")
        elif (folder / "working").exists():
            status = DocumentStatus.WORKING
        else:
            status = DocumentStatus.QUEUED
        return Document(
            folder.name,
            str(raw.get("title", "")),
            status,
            datetime.fromisoformat(raw["created"]),
            reason,
            (folder / "notified").exists(),
            (folder / "documento.pdf").exists(),
        )

    @staticmethod
    def _reason(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""  # the worker may rewrite or remove it mid-read; the status still shows
        return (text.splitlines() or [""])[0][:_REASON_MAX]

    def _status(self, doc_id: str) -> DocumentStatus | None:
        folder = self._dir(doc_id)
        if folder.is_dir():
            doc = self._read_taken(folder)
            return doc.status if doc else None
        if (self._root / "inbox" / f"{doc_id}.json").exists():
            return DocumentStatus.QUEUED
        return None

    def _file(self, doc_id: str, name: str) -> bytes:
        path = self._dir(doc_id) / name
        if self._status(doc_id) is not DocumentStatus.READY:
            raise DocumentNotFoundError(f"Document {doc_id} is not ready")
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise DocumentNotFoundError(f"No {name} for {doc_id}") from exc

    def _delete(self, doc_id: str) -> None:
        folder = self._dir(doc_id)
        status = self._status(doc_id)
        if status is None:
            raise DocumentNotFoundError(f"Unknown document: {doc_id!r}")
        if status is DocumentStatus.WORKING:
            raise DocumentBusyError(f"Document {doc_id} is being written")
        if status is DocumentStatus.QUEUED and not folder.is_dir():
            (self._root / "inbox" / f"{doc_id}.json").unlink(missing_ok=True)
        else:
            shutil.rmtree(folder)

    def _announce(self, doc_id: str) -> None:
        folder = self._dir(doc_id)
        if not folder.is_dir():
            raise DocumentNotFoundError(f"Unknown document: {doc_id!r}")
        (folder / "notified").touch()
