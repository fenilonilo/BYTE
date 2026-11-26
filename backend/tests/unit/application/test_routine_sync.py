from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.application.routine_sync import RoutineSync, run_routine_sync
from app.application.tools.agenda import RoutineTasks
from app.domain.exceptions import RoutineSourceError, ToolArgumentError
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

    async def aclose(self) -> None:
        return None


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


TASKS = (
    RoutineTask(date(2026, 12, 2), "18:00", 40, "Corrida C1", "Saúde", "Furou", "15 min", ""),
    RoutineTask(date(2026, 12, 2), "19:00", 90, "Go sqrt", "Go", "Planejada", "", ""),
    RoutineTask(date(2026, 12, 3), "19:00", 90, "Go inverte", "Go", "", "", ""),
)


class WeekNotion(FakeNotion):
    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        self.windows.append((start, end))
        return tuple(t for t in reversed(TASKS) if start <= t.day < end)  # day order only


@pytest.mark.unit
async def test_routine_tasks_defaults_to_today() -> None:
    notion = WeekNotion()
    out = await RoutineTasks(notion, lambda: THURSDAY).execute({}, "k")
    assert notion.windows == [(date(2026, 12, 3), date(2026, 12, 4))]
    assert out == "qui 03/12 19:00 (90 min) Go inverte [Go]"


@pytest.mark.unit
async def test_routine_tasks_filters_a_period_by_status_and_kind() -> None:
    tool = RoutineTasks(WeekNotion(), lambda: THURSDAY)
    week = {"date": "2026-11-30", "days": 7}
    furou = await tool.execute({**week, "status": "furou"}, "k")
    assert furou == "qua 02/12 18:00 (40 min) Corrida C1 [Saúde, Furou] Mínimo: 15 min."
    go = await tool.execute({**week, "kind": "go", "status": "planejada"}, "k")
    assert go == "qua 02/12 19:00 (90 min) Go sqrt [Go, Planejada]"
    both = await tool.execute({"date": "2026-12-02"}, "k")
    assert [line[10:15] for line in both.splitlines()] == ["18:00", "19:00"]
    assert await tool.execute({"date": "2026-12-05"}, "k") == (
        "nenhuma task no Notion nesse período"
    )
    with pytest.raises(ToolArgumentError):
        await tool.execute({"days": 30}, "k")
