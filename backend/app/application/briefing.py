from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.briefing import (
    cap,
    date_words,
    events_line,
    greeting,
    holiday_line,
    reminders_line,
    tasks_line,
    weather_line,
)
from app.domain.reminders import BRIEFING_PREFIX, Reminder, ReminderKind

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime, time

    from app.application.holiday_calendar import HolidayCalendar
    from app.application.weather_display import WeatherDisplay
    from app.ports.calendar import CalendarPort
    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_source import RoutineSourcePort
    from app.ports.weather import WeatherPort

SECTION_TIMEOUT = 5.0
POLL_SECONDS = 30.0
VALID_FOR = timedelta(hours=2)  # a briefing nobody heard by then is stale
HOLIDAY_AHEAD_DAYS = 7


class Briefing:
    """The day in a few spoken sentences. Pure code: no model call, each part optional."""

    def __init__(  # noqa: PLR0917
        self,
        weather: WeatherPort,
        home: WeatherDisplay,
        calendar: CalendarPort,
        reminders: ReminderStorePort,
        notion: RoutineSourcePort | None,
        clock: Callable[[], datetime],
        extra: Sequence[Callable[[], Awaitable[str | None]]] = (),
        *,
        owner: str = "",
        holidays: HolidayCalendar | None = None,
        timeout: float = SECTION_TIMEOUT,
    ) -> None:
        self._weather = weather
        self._home = home
        self._calendar = calendar
        self._reminders = reminders
        self._notion = notion
        self._clock = clock
        self._extra = tuple(extra)
        self._owner = owner
        self._timeout = timeout
        self._holidays = holidays

    async def compose(self) -> str:
        now = self._clock()
        head = f"{greeting(now, self._owner)} Hoje é {date_words(now.date())}."
        sections = (
            self._holiday_part,  # first: `cap` cuts the tail
            self._weather_part,
            self._events,
            self._reminder_part,
            self._tasks,
            *self._extra,
        )
        parts = await asyncio.gather(*(self._guarded(s) for s in sections))
        return cap(" ".join([head, *(p for p in parts if p)]))

    async def _guarded(self, section: Callable[[], Awaitable[str | None]]) -> str | None:
        try:
            return await asyncio.wait_for(section(), self._timeout)
        except Exception:
            return None

    async def _holiday_part(self) -> str | None:
        if self._holidays is None:
            return None
        today = self._clock().date()
        holiday = await self._holidays.on(today) or await self._holidays.next(HOLIDAY_AHEAD_DAYS)
        return holiday_line(holiday, today) if holiday else None

    async def _weather_part(self) -> str | None:
        forecast = await self._weather.forecast(await self._home.home())
        return weather_line(forecast, self._clock().date())

    async def _events(self) -> str | None:
        return events_line(await self._calendar.list_events(self._clock().date()))

    async def _reminder_part(self) -> str | None:
        owned = [r for r in await self._reminders.all() if r.is_owned]
        return reminders_line(owned, self._clock())

    async def _tasks(self) -> str | None:
        if self._notion is None:
            return None
        today = self._clock().date()
        return tasks_line(await self._notion.tasks(today, today + timedelta(days=1)))


@dataclass(frozen=True, slots=True)
class BriefingSchedule:
    at: time
    days: frozenset[int]  # Monday = 0


async def run_briefing(
    briefing: Briefing,
    store: ReminderStorePort,
    schedule: BriefingSchedule,
    clock: Callable[[], datetime],
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: once a day, put the briefing in the reminder store so the reminder
    pipeline speaks it (and waits for the device if it is offline)."""
    # ponytail: the ack deletes the entry, so a restart inside the 2 h window repeats it once
    done: set[str] = set()
    while True:
        try:
            await _fire_if_due(briefing, store, schedule, clock(), done)
        except Exception as exc:  # the loop must outlive a failing store
            log.error("briefing.failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)


async def _fire_if_due(
    briefing: Briefing,
    store: ReminderStorePort,
    schedule: BriefingSchedule,
    now: datetime,
    done: set[str],
) -> None:
    rid = f"{BRIEFING_PREFIX}{now.date().isoformat()}"
    start = now.replace(hour=schedule.at.hour, minute=schedule.at.minute, second=0, microsecond=0)
    if rid in done or now.weekday() not in schedule.days or not start <= now < start + VALID_FOR:
        return
    done.add(rid)
    if any(r.id == rid for r in await store.all()):
        return
    await store.put(
        Reminder(rid, await briefing.compose(), now, ReminderKind.REMINDER, now + VALID_FOR)
    )
