from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.documents import DocumentStatus
from app.domain.reminders import Reminder, ReminderKind

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime

    from app.domain.documents import Document
    from app.ports.document_store import DocumentStorePort
    from app.ports.logger import LoggerPort
    from app.ports.push import PushPort
    from app.ports.reminders import ReminderStorePort

POLL_SECONDS = 10.0
NOTICE_VALID_FOR = timedelta(hours=2)


class DocumentsListener(ABC):
    """The panel's push socket (a WebSocket in production)."""

    @abstractmethod
    async def changed(self) -> None:
        """A document appeared or changed status. Must not raise."""


class DocumentHub:
    """Announces each finished document once: by voice, on the phone, and to the panel."""

    def __init__(
        self,
        store: DocumentStorePort,
        reminders: ReminderStorePort,
        push: PushPort | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._reminders = reminders
        self._push = push
        self._clock = clock
        self._listeners: list[DocumentsListener] = []
        self._seen: frozenset[tuple[str, DocumentStatus]] = frozenset()

    def attach(self, listener: DocumentsListener) -> None:
        self._listeners.append(listener)

    def detach(self, listener: DocumentsListener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    async def tick(self) -> None:
        docs = await self._store.all()
        for doc in docs:
            if doc.status in (DocumentStatus.READY, DocumentStatus.FAILED) and not doc.announced:
                await self._announce(doc)
        seen = frozenset((d.id, d.status) for d in docs)
        if seen != self._seen:
            self._seen = seen
            for listener in tuple(self._listeners):
                await listener.changed()

    async def _announce(self, doc: Document) -> None:
        ready = doc.status is DocumentStatus.READY
        text = (
            f"O documento {doc.title} está pronto."
            if ready
            else f"Não consegui criar o documento {doc.title}."
        )
        now = self._clock()
        # the id is deterministic: a repeat after a crash replaces, never doubles
        await self._reminders.put(
            Reminder(f"doc-{doc.id}", text, now, ReminderKind.REMINDER, now + NOTICE_VALID_FOR)
        )
        if self._push is not None:
            await self._push.send(
                "Documento pronto" if ready else "Documento falhou", text, "default"
            )
        await self._store.mark_announced(doc.id)


async def run_document_hub(
    hub: DocumentHub,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: poll the document folder; a broken folder is logged and retried."""
    while True:
        try:
            await hub.tick()
        except Exception as exc:  # never let the loop die
            log.error("documents.failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)
