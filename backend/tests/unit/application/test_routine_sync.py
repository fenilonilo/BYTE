from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.application.routine_sync import RoutineSync, run_routine_sync
from app.domain.exceptions import RoutineSourceError
from app.domain.routine import RoutineTask
from app.ports.routine_source import RoutineSourcePort
from tests.fakes.logger import RecordingLogger

THURSDAY = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
GO = RoutineTask(date(2026, 12, 3), "19:00", 90, "Go inverte", "Go", "Planejada", "", "")


class FakeNotion(RoutineSourcePort):
    def __init__(self, *, down: bool = False) -> None:
        self.down = down
        self.windows: list[tuple[date, date]] = []

    async def notes(self) -> str:
        if self.down:
            raise RoutineSourceError("notion 503")
        return "Só Go e corrida."

    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        self.windows.append((start, end))
        return (GO,)


@pytest.mark.unit
async def test_sync_saves_this_and_next_week() -> None:
    saved: list[str] = []
    notion = FakeNotion()
    log = RecordingLogger()
    await RoutineSync(notion, saved.append, lambda: THURSDAY, log).sync()
    assert notion.windows == [(date(2026, 11, 30), date(2026, 12, 14))]
    (text,) = saved
    assert "Só Go e corrida." in text
    assert "- qui 03/12 19:00 (90 min) Go inverte [Go, Planejada]" in text
    assert ("info", "routine.synced", {"tasks": 1}) in log.events


@pytest.mark.unit
async def test_an_outage_keeps_the_last_copy_and_the_loop_alive() -> None:
    saved: list[str] = []
    log = RecordingLogger()
    sync = RoutineSync(FakeNotion(down=True), saved.append, lambda: THURSDAY, log)
    rounds = 0

    async def sleep(_: float) -> None:
        nonlocal rounds
        rounds += 1
        if rounds == 2:
            raise StopAsyncIteration

    with pytest.raises(StopAsyncIteration):
        await run_routine_sync(sync, 3600, log, sleep=sleep)
    assert saved == []
    assert (
        log.events.count(("warning", "routine.sync_failed", {"error": "RoutineSourceError"})) == 2
    )
