from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING

from app.application.briefing import POLL_SECONDS, SECTION_TIMEOUT
from app.domain.briefing import cap
from app.domain.exceptions import DomainError
from app.domain.reminders import Reminder, ReminderKind
from app.domain.routine import week_start
from app.domain.weekly import (
    counts_line,
    money_line,
    next_monday,
    next_week_line,
    running_line,
    streak_line,
    week_id,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import date

    from app.domain.weekly import WeeklySchedule
    from app.ports.diary import DiaryPort
    from app.ports.expenses import ExpensesPort
    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_source import RoutineSourcePort

VALID_FOR = timedelta(hours=2)  # a report nobody heard by then is stale
MAX_CHARS = 600
DIARY_ITEMS = 3


class WeeklyReport:
    """The week in a few spoken sentences. Pure code: no model call, each part optional."""

    def __init__(
        self,
        notion: RoutineSourcePort | None,
        expenses: ExpensesPort,
        clock: Callable[[], datetime],
        *,
        timeout: float = SECTION_TIMEOUT,
        diary: DiaryPort | None = None,
    ) -> None:
        self._notion = notion
        self._expenses = expenses
        self._clock = clock
        self._timeout = timeout
        self._diary = diary

    async def compose(self) -> str:
        # the diary last: at the cap it is the one cut
        sections = (self._tasks, self._money, self._next, self._diary_lines)
        parts = await asyncio.gather(*(self._guarded(s) for s in sections))
        return cap(" ".join(["Resumo da semana.", *(p for p in parts if p)]), MAX_CHARS)

    async def _guarded(self, section: Callable[[], Awaitable[str | None]]) -> str | None:
        try:
            return await asyncio.wait_for(section(), self._timeout)
        except Exception:
            return None

    def _today(self) -> date:
        return self._clock().date()

    async def _tasks(self) -> str | None:
        if self._notion is None:
            return None
        today = self._today()
        monday = week_start(today)
        tasks = await self._notion.tasks(monday, monday + timedelta(days=7))
        lines = (counts_line(tasks), streak_line(tasks, today), running_line(tasks))
        return " ".join(p for p in lines if p) or None

    async def _money(self) -> str | None:
        today = self._today()
        since = today - timedelta(days=6)
        months = sorted({(since.year, since.month), (today.year, today.month)})
        # FinFlow lists the month's fixed bills ahead of their dates: only what already happened
        rows = [
            e for y, m in months for e in await self._expenses.list_expenses(y, m) if e.day <= today
        ]
        try:
            summary = await self._expenses.summary(today.year, today.month)
        except DomainError:
            summary = None
        return money_line(rows, since, summary)

    async def _next(self) -> str | None:
        if self._notion is None:
            return None
        monday = next_monday(self._today())
        return next_week_line(await self._notion.tasks(monday, monday + timedelta(days=1)))

    async def _diary_lines(self) -> str | None:
        if self._diary is None:
            return None
        now = self._clock()
        monday = datetime.combine(week_start(now.date()), time.min, now.tzinfo)
        latest = (await self._diary.list(monday))[:DIARY_ITEMS]
        said = "; ".join(e.summary.rstrip(" .") for e in reversed(latest))
        return f"No diário: {said}." if latest else None


async def run_weekly_report(
    report: WeeklyReport,
    store: ReminderStorePort,
    schedule: WeeklySchedule,
    clock: Callable[[], datetime],
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: once a week, put the report in the reminder store so it is spoken."""
    done: set[str] = set()
    while True:
        try:
            await _fire_if_due(report, store, schedule, clock(), done)
        except Exception as exc:  # the loop must outlive a failing store
            log.error("weekly_report.failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)


async def _fire_if_due(
    report: WeeklyReport,
    store: ReminderStorePort,
    schedule: WeeklySchedule,
    now: datetime,
    done: set[str],
) -> None:
    rid = week_id(now.date())
    start = now.replace(hour=schedule.at.hour, minute=schedule.at.minute, second=0, microsecond=0)
    if rid in done or now.weekday() != schedule.weekday or not start <= now < start + VALID_FOR:
        return
    done.add(rid)
    if any(r.id == rid for r in await store.all()):
        return
    await store.put(
        Reminder(rid, await report.compose(), now, ReminderKind.REMINDER, now + VALID_FOR)
    )
