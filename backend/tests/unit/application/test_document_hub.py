from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_documents import InMemoryDocuments
from app.adapters.memory.silent_speech import SilentSpeech
from app.application.document_hub import DocumentHub, DocumentsListener, run_document_hub
from app.application.reminder_hub import ReminderHub
from app.domain.documents import DocumentJob, DocumentStatus
from app.domain.exceptions import DocumentError
from app.domain.reminders import Reminder, ReminderKind
from app.ports.reminders import ReminderStorePort
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from pathlib import Path

    from app.domain.documents import Document

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
DOC = "0123456789ab"


class Reminders(ReminderStorePort):
    def __init__(self) -> None:
        self.items: dict[str, Reminder] = {}

    async def all(self) -> tuple[Reminder, ...]:
        return tuple(self.items.values())

    async def put(self, reminder: Reminder) -> None:
        self.items[reminder.id] = reminder

    async def remove(self, reminder_id: str) -> None:
        del self.items[reminder_id]


class Listener(DocumentsListener):
    def __init__(self) -> None:
        self.calls = 0

    async def changed(self) -> None:
        self.calls += 1


class BrokenDocuments(InMemoryDocuments):
    async def all(self) -> tuple[Document, ...]:
        raise DocumentError("folder gone")


class Stop(Exception):  # noqa: N818 - ends the endless loop in a test
    pass


async def _store(status: DocumentStatus | None = None) -> InMemoryDocuments:
    store = InMemoryDocuments()
    await store.submit(DocumentJob(DOC, "Relatório", "x", "", NOW))
    if status is not None:
        store.set_status(DOC, status)
    return store


def _hub(store: InMemoryDocuments, push: RecordingPush | None) -> tuple[DocumentHub, Reminders]:
    reminders = Reminders()
    return DocumentHub(store, reminders, push, lambda: NOW), reminders


async def test_ready_is_announced_once() -> None:
    store, push = await _store(DocumentStatus.READY), RecordingPush()
    hub, reminders = _hub(store, push)
    await hub.tick()
    await hub.tick()
    assert reminders.items == {
        f"doc-{DOC}": Reminder(
            f"doc-{DOC}",
            "O documento Relatório está pronto.",
            NOW,
            ReminderKind.REMINDER,
            NOW + timedelta(hours=2),
            phone_fallback=False,
        )
    }
    assert push.sent == [("Documento pronto", "O documento Relatório está pronto.", "default")]
    assert push.links == [f"document:{DOC}"]
    assert (await store.all())[0].announced is True


async def test_failed_text() -> None:
    hub, reminders = _hub(await _store(DocumentStatus.FAILED), RecordingPush())
    await hub.tick()
    assert reminders.items[f"doc-{DOC}"].text == "Não consegui criar o documento Relatório."


async def test_failed_push_title() -> None:
    push = RecordingPush()
    hub, _ = _hub(await _store(DocumentStatus.FAILED), push)
    await hub.tick()
    assert push.sent[0][0] == "Documento falhou"


async def test_queued_is_not_announced() -> None:
    push = RecordingPush()
    hub, reminders = _hub(await _store(), push)
    await hub.tick()
    assert reminders.items == {}
    assert push.sent == []


async def test_without_push_only_the_reminder() -> None:
    store = await _store(DocumentStatus.READY)
    hub, reminders = _hub(store, None)
    await hub.tick()
    assert len(reminders.items) == 1
    assert (await store.all())[0].announced is True


async def test_listener_fires_only_on_change() -> None:
    store = await _store()
    hub, _ = _hub(store, None)
    listener = Listener()
    hub.attach(listener)
    await hub.tick()
    assert listener.calls == 1
    await hub.tick()
    assert listener.calls == 1
    store.set_status(DOC, DocumentStatus.WORKING)
    await hub.tick()
    assert listener.calls == 2
    hub.detach(listener)
    store.set_status(DOC, DocumentStatus.READY)
    await hub.tick()
    assert listener.calls == 2


async def test_loop_survives_a_broken_store() -> None:
    hub, _ = _hub(BrokenDocuments(), None)
    log, naps = RecordingLogger(), list[float]()

    async def sleep(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) == 2:
            raise Stop

    with pytest.raises(Stop):
        await run_document_hub(hub, log, sleep=sleep)
    assert naps == [10.0, 10.0]
    assert log.names() == ["documents.failed", "documents.failed"]


class _PoisonedMark(InMemoryDocuments):
    async def mark_announced(self, doc_id: str) -> None:
        if doc_id == DOC:
            raise DocumentError("meta unwritable")
        await super().mark_announced(doc_id)


class _Raising(Listener):
    async def changed(self) -> None:
        raise RuntimeError("socket gone")


async def test_failed_mark_does_not_push_or_block_others() -> None:
    other = "ba9876543210"
    store, push, log = _PoisonedMark(), RecordingPush(), RecordingLogger()
    for doc_id, title in ((DOC, "Ruim"), (other, "Bom")):
        await store.submit(DocumentJob(doc_id, title, "x", "", NOW))
        store.set_status(doc_id, DocumentStatus.READY)
    reminders = Reminders()
    hub = DocumentHub(store, reminders, push, lambda: NOW, log)
    listener = Listener()
    hub.attach(_Raising())
    hub.attach(listener)
    await hub.tick()
    assert push.sent == [("Documento pronto", "O documento Bom está pronto.", "default")]
    assert listener.calls == 1
    assert log.names() == ["documents.failed"]
    await hub.tick()
    assert len(push.sent) == 1


async def test_reminder_put_once_while_mark_keeps_failing() -> None:
    store = _PoisonedMark()
    await store.submit(DocumentJob(DOC, "Ruim", "x", "", NOW))
    store.set_status(DOC, DocumentStatus.READY)
    reminders = Reminders()
    hub = DocumentHub(store, reminders, None, lambda: NOW, RecordingLogger())
    await hub.tick()
    assert f"doc-{DOC}" in reminders.items
    reminders.items.clear()  # the device acked it
    for _ in range(2):
        await hub.tick()
        assert reminders.items == {}


async def test_one_phone_push_per_document_with_the_reminder_hub(tmp_path: Path) -> None:
    store, push = await _store(DocumentStatus.READY), RecordingPush()
    reminders = JsonReminderStore(tmp_path / "r.json")
    docs = DocumentHub(store, reminders, push, lambda: NOW)
    voice = ReminderHub(
        reminders, SilentSpeech(), InMemoryCalendar(), RecordingLogger(), phone=push
    )
    await docs.tick()
    for minutes in (0, 1, 2, 30):
        await voice.tick(NOW + timedelta(minutes=minutes))
    assert push.sent == [("Documento pronto", "O documento Relatório está pronto.", "default")]
    assert [r.id for r in await reminders.all()] == [f"doc-{DOC}"]
