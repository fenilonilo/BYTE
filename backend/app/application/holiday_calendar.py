from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import date, timedelta
from typing import TYPE_CHECKING, cast

from app.application.tools.args import same
from app.domain.holidays import Holiday, in_year

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from app.ports.holidays import HolidayPort
    from app.ports.logger import LoggerPort
    from app.ports.state import StatePort

_NATIONAL = "holidays_national"  # {year: [[date, name], ...]}
_TAUGHT = "holidays_taught"  # {"items": [[date, name, yearly], ...]}
_SKIPPED = "holidays_skipped"  # {"days": [date, ...]}
RETRY_AFTER = timedelta(hours=1)
FETCH_WAIT = 4.0  # seconds; gives up before the 5 s briefing and diagnostics timeouts


class HolidayCalendar:
    """National holidays (cached per year), the ones the owner taught and the skipped days.

    Reading never raises: a failing source or state means "not a holiday", "not skipped".
    Writing raises, so nothing is confirmed that was not saved."""

    def __init__(
        self,
        port: HolidayPort,
        state: StatePort,
        clock: Callable[[], datetime],
        log: LoggerPort,
    ) -> None:
        self._port = port
        self._state = state
        self._clock = clock
        self._log = log
        self._cache: dict[int, tuple[Holiday, ...]] = {}
        self._retry: dict[int, datetime] = {}
        self._fetching: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._writing = asyncio.Lock()

    async def on(self, day: date) -> Holiday | None:
        # taught first: a slow vendor must not hide what is already known
        taught = next((h for h in await self._taught_in(day.year) if h.day == day), None)
        return taught or next((h for h in await self._national(day.year) if h.day == day), None)

    async def upcoming(self, within_days: int) -> tuple[Holiday, ...]:
        """From today to `within_days` ahead, soonest first."""
        today = self._clock().date()
        last = today + timedelta(days=within_days)
        years = range(today.year, last.year + 1)
        found = await asyncio.gather(
            *(self._taught_in(y) for y in years), *(self._national(y) for y in years)
        )
        inside = (h for group in found for h in group if today <= h.day <= last)
        return tuple(sorted(inside, key=lambda h: h.day))

    async def next(self, within_days: int) -> Holiday | None:
        today = self._clock().date()
        return next((h for h in await self.upcoming(within_days) if h.day > today), None)

    async def ready(self, year: int) -> bool:
        """Whether the national holidays of `year` are known."""
        return bool(await self._national(year))

    async def teach(self, day: date, name: str, yearly: bool) -> None:
        async with self._writing:
            kept = [i for i in await self._items() if not same(i[1], name)]
            await self._state.write(_TAUGHT, {"items": [*kept, [day.isoformat(), name, yearly]]})

    async def forget(self, name: str) -> bool:
        """Only taught holidays can be forgotten; False when none has that name."""
        async with self._writing:
            items = await self._items()
            kept = [i for i in items if not same(i[1], name)]
            if len(kept) == len(items):
                return False
            await self._state.write(_TAUGHT, {"items": kept})
            return True

    async def skip(self, day: date) -> None:
        """No "dias úteis" action runs on `day`."""
        async with self._writing:
            today = self._clock().date().isoformat()
            days = {*await self._skipped_days(), day.isoformat()}
            await self._state.write(_SKIPPED, {"days": sorted(d for d in days if d >= today)})

    async def skipped(self, day: date) -> bool:
        """State only: the scheduler's tick never waits for a vendor."""
        try:
            return day.isoformat() in await self._skipped_days()
        except Exception as exc:
            self._log.warning("holidays.failed", error=type(exc).__name__)
            return False

    async def _skipped_days(self) -> list[str]:
        return cast("list[str]", (await self._state.read(_SKIPPED)).get("days", []))

    async def _items(self) -> list[tuple[str, str, bool]]:
        return cast(
            "list[tuple[str, str, bool]]", (await self._state.read(_TAUGHT)).get("items", [])
        )

    async def _taught_in(self, year: int) -> tuple[Holiday, ...]:
        try:
            found: list[Holiday] = []
            for text, name, yearly in await self._items():
                day = date.fromisoformat(text)
                if yearly:
                    found.append(Holiday(in_year(day, year), name))
                elif day.year == year:
                    found.append(Holiday(day, name))
            return tuple(found)
        except Exception as exc:
            self._log.warning("holidays.failed", error=type(exc).__name__)
            return ()

    async def _national(self, year: int) -> tuple[Holiday, ...]:
        if year in self._cache:
            return self._cache[year]
        async with self._fetching[year]:
            if year not in self._cache and (cached := await self._stored(year)):
                self._cache[year] = cached
            if year not in self._cache:
                await self._fetch(year)
            return self._cache.get(year, ())

    async def _stored(self, year: int) -> tuple[Holiday, ...]:
        try:
            items = cast(
                "list[tuple[str, str]]", (await self._state.read(_NATIONAL)).get(str(year), [])
            )
            return tuple(Holiday(date.fromisoformat(d), name) for d, name in items)
        except Exception as exc:
            self._log.warning("holidays.failed", error=type(exc).__name__)
            return ()

    async def _fetch(self, year: int) -> None:
        now = self._clock()
        if year in self._retry and now < self._retry[year]:
            return
        # marked before the call: a caller that gives up first must not cause another one
        self._retry[year] = now + RETRY_AFTER
        try:
            async with asyncio.timeout(FETCH_WAIT):
                found = await self._port.national(year)
            self._cache[year] = found
            async with self._writing:  # years are fetched at the same time, into one value
                stored = await self._state.read(_NATIONAL)
                stored[str(year)] = [[h.day.isoformat(), h.name] for h in found]
                await self._state.write(_NATIONAL, stored)
        except Exception as exc:
            self._log.warning("holidays.fetch_failed", year=year, error=type(exc).__name__)
