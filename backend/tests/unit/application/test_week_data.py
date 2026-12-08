from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.application.week_data import WeekData
from app.domain.documents import MAX_ATTACHMENT
from app.domain.exceptions import CalendarError
from app.domain.routine import RoutineTask

pytestmark = pytest.mark.unit

FRIDAY = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
CLOCK = lambda: FRIDAY  # noqa: E731


def task(day: date, title: str, kind: str, status: str) -> RoutineTask:
    return RoutineTask(day, "08:00", 30, title, kind, status, "", "", f"{day}{title}")


class BrokenCalendar(InMemoryCalendar):
    async def list_events(self, day: date):  # type: ignore[override]
        raise CalendarError("down")


async def build(
    calendar: InMemoryCalendar | None = None, *, notion: bool = True, many: int = 0
) -> str:
    routine = InMemoryRoutine(
        [
            task(date(2026, 11, 30), "Corrida longa", "Go", "Feita"),
            task(date(2026, 12, 2), "Estudar", "Estudo", "Furou"),
            task(date(2026, 12, 7), "Planejar", "Plano", "Planejada"),
        ]
    )
    expenses = InMemoryExpenses()
    await expenses.add_expense("a", 1500, "Mercado", "feira", date(2026, 12, 3))
    await expenses.add_expense("b", 2500, "Mercado", "super", date(2026, 12, 4))
    await expenses.add_expense("c", 900, "Lazer", "futuro", date(2026, 12, 20))
    for i in range(many):
        await expenses.add_expense(f"m{i}", 100, "Muito", "x" * 80, date(2026, 12, 1))
    cal = calendar or InMemoryCalendar()
    if calendar is None:
        await cal.create_event("e", "Dentista", datetime(2026, 12, 2, 10, 0, tzinfo=UTC), 60)
    return await WeekData(routine if notion else None, expenses, cal, CLOCK).compose()


async def test_sections_and_content() -> None:
    text = await build()
    for header in ("## Tarefas", "## Gastos (últimos 7 dias)", "## Agenda", "## Próxima semana"):
        assert header in text
    assert "Corrida longa [Go, Feita]" in text
    assert "Estudar [Estudo, Furou]" in text
    assert "feira" in text and "super" in text
    assert "futuro" not in text
    assert "Mercado: R$ 40,00" in text
    assert "Saldo do mês: R$ -49,00" in text
    assert "- 02/12 10:00 Dentista (60 min)" in text
    assert "Planejar" in text


async def test_without_notion_tasks_unavailable() -> None:
    text = await build(notion=False)
    assert "## Tarefas\nindisponível" in text
    assert "## Próxima semana\nindisponível" in text
    assert "feira" in text


async def test_calendar_failure_isolated() -> None:
    text = await build(BrokenCalendar())
    assert "## Agenda\nindisponível" in text
    assert "Corrida longa" in text and "feira" in text


async def test_truncated_to_max() -> None:
    text = await build(many=1000)
    assert len(text) <= MAX_ATTACHMENT
    for header in ("## Tarefas", "## Gastos (últimos 7 dias)", "## Agenda", "## Próxima semana"):
        assert header in text
    assert "(cortado)" in text
    assert "Dentista" in text


class KeyErrorCalendar(InMemoryCalendar):
    async def list_events(self, day: date):  # type: ignore[override]
        raise KeyError("bug")


class HangingCalendar(InMemoryCalendar):
    async def list_events(self, day: date):  # type: ignore[override]
        await asyncio.Event().wait()


async def test_non_domain_exception_isolated() -> None:
    text = await build(KeyErrorCalendar())
    assert "## Agenda\nindisponível" in text
    assert "feira" in text


async def test_timeout_isolated() -> None:
    week = WeekData(None, InMemoryExpenses(), HangingCalendar(), CLOCK, timeout=0)
    text = await week.compose()
    assert "## Agenda\nindisponível" in text
