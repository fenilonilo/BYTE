from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.application.routine_nudge import run_routine_nudge
from app.domain.exceptions import ReminderNotFoundError, RoutineSourceError
from app.domain.reminders import Reminder, ReminderKind
from app.domain.routine import RoutineTask, nudge_text
from app.ports.reminders import ReminderStorePort
from tests.fakes.logger import RecordingLogger

pytestmark = pytest.mark.unit

AT = time(21, 45)
NOW = datetime(2026, 12, 4, 21, 45, tzinfo=UTC)
TODAY = NOW.date()


class Store(ReminderStorePort):
    def __init__(self) -> None:
        self.items: dict[str, Reminder] = {}

    async def all(self) -> tuple[Reminder, ...]:
        return tuple(self.items.values())

    async def put(self, reminder: Reminder) -> None:
        self.items[reminder.id] = reminder

    async def remove(self, reminder_id: str) -> None:
        if self.items.pop(reminder_id, None) is None:
            raise ReminderNotFoundError(reminder_id)


def task(title: str, status: str, minimum: str = "", start: str = "19:00") -> RoutineTask:
    return RoutineTask(TODAY, start, None, title, "Go", status, minimum, "", title)


async def run(source: InMemoryRoutine, store: Store, readings: list[datetime]) -> RecordingLogger:
    log = RecordingLogger()
    clock = iter(readings)
    sleeps = 0

    async def sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps >= len(readings):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_routine_nudge(source, store, AT, lambda: next(clock), log, sleep=sleep)
    return log


def test_nudge_text_lists_pending_with_minimums() -> None:
    text = nudge_text(
        [
            task("Corrida", "Planejada", "15 min caminhando", "18:00"),
            task("Go", "", "10 min"),
            task("Inglês", "Feita"),
        ]
    )
    assert text == (
        "Ainda falta hoje: Corrida, versão mínima 15 minutos caminhando; "
        "Go, versão mínima 10 minutos."
    )


def test_nudge_text_is_none_when_nothing_pending() -> None:
    assert nudge_text([task("Go", "Feita"), task("Corrida", "Furou")]) is None


async def test_fires_once_with_a_hidden_id() -> None:
    store = Store()
    source = InMemoryRoutine([task("Go", "Planejada", "10 min")])
    later = NOW + timedelta(minutes=1)
    await run(source, store, [NOW, later, later])
    (nudge,) = store.items.values()
    assert nudge.id == "nudge-2026-12-04"
    assert not nudge.is_owned
    assert nudge.text == "Ainda falta hoje: Go, versão mínima 10 minutos."


async def test_waits_for_the_time_and_skips_a_stale_window() -> None:
    store = Store()
    source = InMemoryRoutine([task("Go", "Planejada")])
    await run(source, store, [NOW.replace(minute=44), NOW.replace(hour=23)])
    assert store.items == {}


async def test_nothing_pending_puts_nothing() -> None:
    store = Store()
    await run(InMemoryRoutine([task("Go", "Feita")]), store, [NOW, NOW])
    assert store.items == {}


async def test_existing_nudge_is_not_duplicated() -> None:
    store = Store()
    await store.put(Reminder("nudge-2026-12-04", "antigo", NOW, ReminderKind.REMINDER))
    await run(InMemoryRoutine([task("Go", "Planejada")]), store, [NOW])
    assert store.items["nudge-2026-12-04"].text == "antigo"


async def test_failing_notion_is_logged_and_retried() -> None:
    class Flaky(InMemoryRoutine):
        failed = False

        async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
            if not self.failed:
                self.failed = True
                raise RoutineSourceError("down")
            return await super().tasks(start, end)

    store = Store()
    log = await run(Flaky([task("Go", "Planejada")]), store, [NOW, NOW])
    assert "routine_nudge.failed" in log.names()
    assert "nudge-2026-12-04" in store.items
