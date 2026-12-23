from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.actions import REPEAT_WORDS
from app.domain.finance import brl
from app.domain.parcels import arrives_today, name, status_words
from app.domain.reminders import ReminderKind
from app.domain.today import TodayItem, sort_items

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import date, datetime

    from app.application.holiday_calendar import HolidayCalendar
    from app.domain.parcels import Parcel
    from app.domain.plans import BlockAlert
    from app.ports.actions import ActionStorePort
    from app.ports.calendar import CalendarPort
    from app.ports.expenses import ExpensesPort
    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_source import RoutineSourcePort

SOURCE_TIMEOUT = 8.0  # one slow vendor must not hold the whole panel section
FRONT_NAMES = {"go": "Go", "corrida": "Corrida"}


@dataclass(frozen=True, slots=True)
class Today:
    day: date
    items: list[TodayItem]
    unavailable: list[str]


class TodayTimeline:
    """Everything dated today, read concurrently; a failing source is only listed as missing."""

    def __init__(
        self,
        calendar: CalendarPort,
        reminders: ReminderStorePort,
        actions: ActionStorePort,
        expenses: ExpensesPort,
        *,
        clock: Callable[[], datetime],
        log: LoggerPort,
        routine: RoutineSourcePort | None = None,
        alerts: Sequence[BlockAlert] = (),
        holidays: HolidayCalendar | None = None,
        parcels: Callable[[], Awaitable[Sequence[Parcel]]] | None = None,
    ) -> None:
        self._calendar = calendar
        self._reminders = reminders
        self._actions = actions
        self._expenses = expenses
        self._clock = clock
        self._log = log
        self._routine = routine
        self._alerts = alerts
        self._holidays = holidays
        self._parcels = parcels

    async def read(self) -> Today:
        now = self._clock()
        day = now.date()
        sources: dict[str, Awaitable[list[TodayItem]]] = {}
        if self._holidays is not None:  # first source: it heads the untimed items
            sources["holidays"] = self._holiday(day, self._holidays)
        sources |= {
            "calendar": self._events(day, now),
            "reminders": self._owned_reminders(day, now),
            "actions": self._due_actions(day, now),
            "bills": self._bills(day),
        }
        if self._routine is not None:
            sources["notion"] = self._tasks(day, self._routine)
        if self._parcels is not None:
            sources["parcels"] = self._arriving(day, self._parcels)
        results = await asyncio.gather(
            *(asyncio.wait_for(c, SOURCE_TIMEOUT) for c in sources.values()),
            return_exceptions=True,
        )
        items: list[TodayItem] = []
        unavailable: list[str] = []
        for source, result in zip(sources, results, strict=True):
            if isinstance(result, BaseException):
                if not isinstance(result, Exception):
                    raise result
                self._log.warning("today.source_failed", source=source, error=type(result).__name__)
                unavailable.append(source)
            else:
                items.extend(result)
        # their alerts stay silent on a holiday; an unknown day keeps them
        if not any(i.kind == "holiday" for i in items):
            items = self._block_alerts(day) + items
        return Today(day, sort_items(items), unavailable)

    async def _holiday(self, day: date, holidays: HolidayCalendar) -> list[TodayItem]:
        holiday = await holidays.on(day)
        return [TodayItem(None, "holiday", holiday.name)] if holiday else []

    async def _arriving(
        self, day: date, parcels: Callable[[], Awaitable[Sequence[Parcel]]]
    ) -> list[TodayItem]:
        items: list[TodayItem] = []
        for p in await parcels():
            if arrives_today(p, day):
                title = name(p).strip('"')  # on a screen, not spoken: no quoting
                items.append(
                    TodayItem(
                        None, "parcel", title[:1].upper() + title[1:], status_words(p), None, p.id
                    )
                )
        return items

    async def _events(self, day: date, now: datetime) -> list[TodayItem]:
        return [
            TodayItem(
                f"{e.start.astimezone(now.tzinfo):%H:%M}",
                "event",
                e.title,
                f"{e.duration_minutes} min",
                None,
                e.id,
            )
            for e in await self._calendar.list_events(day)
        ]

    async def _tasks(self, day: date, routine: RoutineSourcePort) -> list[TodayItem]:
        tasks = await routine.tasks(day, day + timedelta(days=1))
        return [
            TodayItem(
                t.start or None,
                "task",
                t.title,
                t.minimum or None,
                t.status or "Planejada",
                t.id or None,
            )
            for t in tasks
        ]

    async def _owned_reminders(self, day: date, now: datetime) -> list[TodayItem]:
        return [
            TodayItem(
                f"{r.at.astimezone(now.tzinfo):%H:%M}",
                "alarm" if r.kind is ReminderKind.ALARM else "reminder",
                r.text,
                None,
                None,
                r.id,
            )
            for r in await self._reminders.all()
            if r.is_owned and r.at.astimezone(now.tzinfo).date() == day
        ]

    async def _due_actions(self, day: date, now: datetime) -> list[TodayItem]:
        return [
            TodayItem(
                f"{a.at.astimezone(now.tzinfo):%H:%M}",
                "action",
                a.label,
                REPEAT_WORDS[a.repeat] or None,
                None,
                a.id,
            )
            for a in await self._actions.all()
            if a.at.astimezone(now.tzinfo).date() == day
        ]

    async def _bills(self, day: date) -> list[TodayItem]:
        return [
            TodayItem(None, "bill", b.description, brl(b.amount_cents), "A pagar", b.id)
            for b in await self._expenses.bills(day.year, day.month)
            if b.due == day
        ]

    def _block_alerts(self, day: date) -> list[TodayItem]:
        return [
            TodayItem(f"{a.at:%H:%M}", "alert", f"Bloco de {_front(a.front)}", None, None, a.front)
            for a in self._alerts
            if day.weekday() in a.weekdays
        ]


def _front(front: str) -> str:
    return FRONT_NAMES.get(front, front)
