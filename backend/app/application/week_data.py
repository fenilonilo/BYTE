from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.briefing import SECTION_TIMEOUT
from app.domain.documents import MAX_ATTACHMENT
from app.domain.exceptions import DomainError
from app.domain.finance import brl
from app.domain.routine import task_line, week_start

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import date, datetime

    from app.domain.routine import RoutineTask
    from app.ports.calendar import CalendarPort
    from app.ports.expenses import ExpensesPort
    from app.ports.routine_source import RoutineSourcePort

UNAVAILABLE = "indisponível"
MAX_SECTION = MAX_ATTACHMENT // 4 - 100  # four sections plus headers stay under the cap


class WeekData:
    """The owner's real week as plain text for a document job. Pure code: no model call."""

    def __init__(
        self,
        notion: RoutineSourcePort | None,
        expenses: ExpensesPort,
        calendar: CalendarPort,
        clock: Callable[[], datetime],
        *,
        timeout: float = SECTION_TIMEOUT,
    ) -> None:
        self._notion = notion
        self._expenses = expenses
        self._calendar = calendar
        self._clock = clock
        self._timeout = timeout

    async def compose(self) -> str:
        sections = (
            ("Tarefas", self._tasks),
            ("Gastos (últimos 7 dias)", self._money),
            ("Agenda", self._agenda),
            ("Próxima semana", self._next),
        )
        bodies = await asyncio.gather(*(self._guarded(s) for _, s in sections))
        text = "\n\n".join(
            f"## {name}\n{body}" for (name, _), body in zip(sections, bodies, strict=True)
        )
        return text[:MAX_ATTACHMENT]

    async def _guarded(self, section: Callable[[], Awaitable[str]]) -> str:
        try:
            body = await asyncio.wait_for(section(), self._timeout) or "nada registrado"
        except Exception:  # one broken source must never fail the job
            return UNAVAILABLE
        return body if len(body) <= MAX_SECTION else body[:MAX_SECTION] + "\n(cortado)"

    def _today(self) -> date:
        return self._clock().date()

    async def _week_tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        if self._notion is None:
            raise DomainError("no notion")
        return await self._notion.tasks(start, end)

    async def _tasks(self) -> str:
        monday = week_start(self._today())
        tasks = await self._week_tasks(monday, monday + timedelta(days=7))
        return "\n".join(task_line(t) for t in sorted(tasks, key=lambda t: (t.day, t.start)))

    async def _next(self) -> str:
        monday = week_start(self._today()) + timedelta(days=7)
        tasks = await self._week_tasks(monday, monday + timedelta(days=7))
        return "\n".join(task_line(t) for t in sorted(tasks, key=lambda t: (t.day, t.start)))

    async def _money(self) -> str:
        today = self._today()
        since = today - timedelta(days=6)
        months = sorted({(since.year, since.month), (today.year, today.month)})
        # FinFlow lists the month's fixed bills ahead of their dates: only what already happened
        rows = [
            e
            for y, m in months
            for e in await self._expenses.list_expenses(y, m)
            if since <= e.day <= today
        ]
        totals: dict[str, int] = {}
        for e in rows:
            totals[e.category] = totals.get(e.category, 0) + e.amount_cents
        lines = [f"Total {c}: {brl(v)}" for c, v in sorted(totals.items(), key=lambda kv: -kv[1])]
        summary = await self._expenses.summary(today.year, today.month)
        lines.append(f"Saldo do mês: {brl(summary.balance_cents)}")
        lines += [
            f"- {e.day:%d/%m} {e.category} {brl(e.amount_cents)} {e.description}"
            for e in sorted(rows, key=lambda e: e.day)
        ]
        return "\n".join(lines)

    async def _agenda(self) -> str:
        today = self._today()
        days = [week_start(today) + timedelta(days=i) for i in range(today.weekday() + 1)]
        per_day = await asyncio.gather(*(self._calendar.list_events(d) for d in days))
        return "\n".join(
            f"- {e.start:%d/%m %H:%M} {e.title} ({e.duration_minutes} min)"
            for events in per_day
            for e in events
        )
