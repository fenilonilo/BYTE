from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.memory.in_memory_diary import InMemoryDiary
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.api import deps
from app.api.control import router
from app.application.tools.weekly_report import WeeklyReportTool
from app.application.weekly_report import WeeklyReport, run_weekly_report
from app.domain.diary import DiaryEntry
from app.domain.exceptions import ConfigError, DiaryError, RoutineSourceError
from app.domain.routine import RoutineTask
from app.domain.weekly import (
    WeeklySchedule,
    counts_line,
    parse_weekly_report,
    streak_days,
    week_id,
)
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings
from tests.unit.application.test_briefing import MemReminders

pytestmark = pytest.mark.unit

SUNDAY = datetime(2026, 12, 6, 15, 45, tzinfo=UTC)
MONDAY = date(2026, 11, 30)
SCHEDULE = WeeklySchedule(6, time(15, 45))


def task(
    day: date, status: str, kind: str = "Go", title: str = "T", start: str = "08:00"
) -> RoutineTask:
    return RoutineTask(day, start, None, title, kind, status, "", "", f"{day}{title}{start}")


def week() -> list[RoutineTask]:
    d = [MONDAY + timedelta(days=i) for i in range(7)]
    return [
        task(d[0], "Feita"),
        task(d[1], "Mínima", "Corrida"),
        task(d[2], "Furou"),
        task(d[3], "Feita", "Corrida"),
        task(d[4], "Feita"),
        task(d[4], "Mínima", "Corrida", "R2"),
        task(d[6], "Planejada"),
    ]


def test_counts_per_kind() -> None:
    assert counts_line(week()) == (
        "Tarefas da semana: Corrida, 1 feita, 2 mínimas; Go, 2 feitas, 1 furou, 1 ainda planejada."
    )


def test_streak_stops_at_a_failed_day_and_skips_empty_days() -> None:
    tasks = week()
    assert streak_days(tasks, MONDAY + timedelta(days=4)) == 2  # Fri, Thu ok; Wed furou
    assert streak_days(tasks, MONDAY + timedelta(days=6)) == 0  # Sunday still planned
    assert streak_days(tasks, MONDAY + timedelta(days=1)) == 2


def test_schedule_parse() -> None:
    assert parse_weekly_report("") is None
    assert parse_weekly_report("6@15:45") == SCHEDULE
    for bad in ("7@10:00", "6@25:00", "domingo"):
        with pytest.raises(ConfigError):
            parse_weekly_report(bad)
    assert week_id(date(2026, 12, 6)) == "week-2026-49"


class Down(InMemoryRoutine):
    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        raise RoutineSourceError("down")


class Slow(InMemoryRoutine):
    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        await asyncio.sleep(1)
        return ()


async def money() -> InMemoryExpenses:
    ex = InMemoryExpenses()
    await ex.add_expense("a", 10000, "Mercado", "x", date(2026, 12, 2))
    await ex.add_expense("b", 5050, "Lazer", "x", date(2026, 12, 5))
    await ex.add_expense("c", 900, "Casa", "x", date(2026, 12, 5))
    await ex.add_expense("old", 99900, "Viagem", "x", date(2026, 11, 20))
    await ex.add_expense("later", 38000, "Saúde", "Unimed", date(2026, 12, 12))  # not yet due
    return ex


def clock() -> datetime:
    return SUNDAY


async def test_compose_all_sections() -> None:
    tasks = [*week(), task(date(2026, 12, 7), "Planejada", "Go", "Treino")]
    text = await WeeklyReport(InMemoryRoutine(tasks), await money(), clock).compose()
    assert text.startswith("Resumo da semana. Tarefas da semana:")
    assert "Corridas feitas: 3." in text
    assert "159 reais e 50 centavos, mais em Mercado, Lazer" in text
    assert "Segunda começa com: Treino." in text
    assert len(text) <= 600


async def test_compose_survives_failing_and_slow_sections() -> None:
    down = await WeeklyReport(Down(), await money(), clock).compose()
    assert "Gastos" in down
    assert "Tarefas" not in down
    slow = await WeeklyReport(Slow(), await money(), clock, timeout=0.01).compose()
    assert "Gastos" in slow
    assert await WeeklyReport(None, InMemoryExpenses(), clock).compose() == "Resumo da semana."


async def diary(*entries: tuple[int, str]) -> InMemoryDiary:
    store = InMemoryDiary()
    for n, (days_ago, summary) in enumerate(entries):
        await store.add(DiaryEntry(str(n), SUNDAY - timedelta(days=days_ago), "t", summary))
    return store


async def test_diary_lists_the_last_three_summaries_of_the_week() -> None:
    store = await diary(
        (7, "semana passada"), (6, "um."), (4, "dois"), (2, "três "), (0, "quatro.")
    )
    text = await WeeklyReport(None, InMemoryExpenses(), clock, diary=store).compose()
    assert text == "Resumo da semana. No diário: dois; três; quatro."


async def test_full_diary_summaries_do_not_push_the_other_sections_out() -> None:
    store = await diary((2, "a" * 120), (1, "b" * 120), (0, "c" * 120))
    tasks = [*week(), task(date(2026, 12, 7), "Planejada", "Go", "Treino")]
    text = await WeeklyReport(InMemoryRoutine(tasks), await money(), clock, diary=store).compose()
    assert "Segunda começa com: Treino." in text
    assert len(text) <= 600


async def test_an_unreadable_diary_costs_only_its_line() -> None:
    class Bad(InMemoryDiary):
        async def list(self, since: datetime) -> tuple[DiaryEntry, ...]:
            raise DiaryError("x")

    text = await WeeklyReport(None, await money(), clock, diary=Bad()).compose()
    assert "Gastos" in text
    assert "diário" not in text


async def test_tool_returns_the_text() -> None:
    report = WeeklyReport(None, await money(), clock)
    assert await WeeklyReportTool(report).execute({}, "k") == await report.compose()


async def run_loop(report: WeeklyReport, store: MemReminders, readings: list[datetime]) -> None:
    it = iter(readings)
    sleeps = 0

    async def sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps >= len(readings):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_weekly_report(
            report, store, SCHEDULE, lambda: next(it), RecordingLogger(), sleep=sleep
        )


async def test_loop_fires_once_per_week_and_not_owned() -> None:
    store = MemReminders()
    report = WeeklyReport(None, await money(), clock)
    early = SUNDAY - timedelta(minutes=5)
    await run_loop(report, store, [early, SUNDAY, SUNDAY + timedelta(minutes=1)])
    assert list(store.items) == ["week-2026-49"]
    assert not store.items["week-2026-49"].is_owned
    store.items.clear()
    await run_loop(report, store, [SUNDAY - timedelta(days=1), SUNDAY + timedelta(hours=3)])
    assert not store.items


def test_route() -> None:
    report = WeeklyReport(None, InMemoryExpenses(), clock)
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_weekly_report] = lambda: report
    client = TestClient(app)
    assert client.get("/api/v1/weekly-report").status_code == 401
    res = client.get("/api/v1/weekly-report", headers={"Authorization": f"Bearer {TOKEN}"})
    assert res.json() == {"text": "Resumo da semana."}
