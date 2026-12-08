from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_muse import InMemoryMuseQueue
from app.application import diagnostic_probes as probes
from app.application.muse_hub import MuseHub, run_muse_hub
from app.domain.exceptions import MuseError
from app.domain.muse import MuseTask, MuseTaskStatus
from app.ports.reminders import ReminderStorePort
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from app.domain.reminders import Reminder

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


class Reminders(ReminderStorePort):
    def __init__(self) -> None:
        self.items: dict[str, Reminder] = {}
        self.puts = 0

    async def all(self) -> tuple[Reminder, ...]:
        return tuple(self.items.values())

    async def put(self, reminder: Reminder) -> None:
        self.puts += 1
        self.items[reminder.id] = reminder

    async def remove(self, reminder_id: str) -> None:
        del self.items[reminder_id]


class Stop(Exception):  # noqa: N818 - ends the endless loop in a test
    pass


class FlakyArchive(InMemoryMuseQueue):
    def __init__(self) -> None:
        super().__init__(lambda: NOW)
        self.fail = True

    async def archive(self, task_id: str) -> None:
        if self.fail:
            raise MuseError("locked")
        await super().archive(task_id)


class BrokenQueue(InMemoryMuseQueue):
    async def recent(self, limit: int) -> tuple[MuseTask, ...]:
        raise MuseError("gone")


async def _finished(
    status: MuseTaskStatus,
    result: str | None = None,
    error: str | None = None,
    queue: InMemoryMuseQueue | None = None,
) -> tuple[InMemoryMuseQueue, str]:
    queue = queue or InMemoryMuseQueue(lambda: NOW)
    task = await queue.submit("x")
    queue.finish(task.id, status, result, error)
    return queue, task.id


async def _tick(
    status: MuseTaskStatus, result: str | None = None, error: str | None = None
) -> tuple[RecordingPush, Reminders]:
    queue, _ = await _finished(status, result, error)
    push, reminders = RecordingPush(), Reminders()
    await MuseHub(queue, reminders, push, lambda: NOW).tick()
    return push, reminders


async def test_done_text() -> None:
    push, reminders = await _tick(MuseTaskStatus.DONE, result="feito")
    assert push.sent == [("Muse respondeu", "O Muse terminou: feito", "default")]
    (rem,) = reminders.items.values()
    assert rem.text == "O Muse terminou: feito"
    assert rem.phone_fallback is False


async def test_failed_text() -> None:
    push, _ = await _tick(MuseTaskStatus.FAILED, error="quebrou")
    assert push.sent == [("Muse falhou", "O Muse não conseguiu: quebrou", "default")]


async def test_failed_without_reason() -> None:
    push, _ = await _tick(MuseTaskStatus.FAILED)
    assert push.sent[0][1] == "O Muse não conseguiu: sem motivo"


async def test_expired_text() -> None:
    push, _ = await _tick(MuseTaskStatus.EXPIRED)
    assert push.sent == [("Muse não respondeu", "O Muse não pegou a tarefa a tempo.", "default")]


async def test_long_multiline_result_is_one_short_line() -> None:
    push, _ = await _tick(MuseTaskStatus.DONE, result="linha\n\n  um\t" * 1000)
    text = push.sent[0][1]
    assert "\n" not in text
    assert text.endswith("…")
    assert len(text) <= 218


async def test_announced_once_across_ticks() -> None:
    queue, _ = await _finished(MuseTaskStatus.DONE, result="ok")
    push, reminders = RecordingPush(), Reminders()
    hub = MuseHub(queue, reminders, push, lambda: NOW)
    await hub.tick()
    await hub.tick()
    assert len(push.sent) == 1
    assert reminders.puts == 1


async def test_failed_archive_retries_without_second_reminder_or_push() -> None:
    queue = FlakyArchive()
    _, task_id = await _finished(MuseTaskStatus.DONE, result="ok", queue=queue)
    push, reminders, log = RecordingPush(), Reminders(), RecordingLogger()
    hub = MuseHub(queue, reminders, push, lambda: NOW, log)
    await hub.tick()
    await hub.tick()
    assert reminders.puts == 1
    assert push.sent == []
    queue.fail = False
    await hub.tick()
    assert reminders.puts == 1
    assert len(push.sent) == 1
    assert (await queue.unannounced_finished()) == ()
    assert task_id in {t.id for t in await queue.recent(5)}


async def test_no_push_configured() -> None:
    queue, _ = await _finished(MuseTaskStatus.DONE, result="ok")
    reminders = Reminders()
    await MuseHub(queue, reminders, None, lambda: NOW).tick()
    assert len(reminders.items) == 1
    assert (await queue.unannounced_finished()) == ()


async def test_loop_survives_a_failing_tick() -> None:
    class Boom(MuseHub):
        async def tick(self) -> None:
            raise RuntimeError("x")

    boom = Boom(InMemoryMuseQueue(lambda: NOW), Reminders(), None, lambda: NOW)
    log, naps = RecordingLogger(), list[float]()

    async def sleep(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) == 2:
            raise Stop

    with pytest.raises(Stop):
        await run_muse_hub(boom, log, sleep=sleep)
    assert naps == [10.0, 10.0]
    assert log.names() == ["muse.failed", "muse.failed"]


async def test_probe() -> None:
    queue = InMemoryMuseQueue(lambda: NOW)
    assert await probes.muse(queue)() == probes.OK
    assert await probes.muse(BrokenQueue(lambda: NOW))() == (
        "error",
        "fila do Muse indisponível",
    )
