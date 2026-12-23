"""What the owner should know now: composed by code, each source guarded on its own."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.briefing import HOLIDAY_AHEAD_DAYS, SECTION_TIMEOUT
from app.application.server_status import server_report
from app.domain.briefing import RAIN_WARNING, cap, holiday_line
from app.domain.diagnostics import summarize
from app.domain.notices import kind_of
from app.domain.phrases import Phrases
from app.domain.reminders import AUTO_PREFIX, spoken_time

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Collection, Sequence
    from datetime import datetime

    from app.application.diagnostics import Diagnostics
    from app.application.holiday_calendar import HolidayCalendar
    from app.application.notice_desk import NoticeDesk
    from app.domain.notices import Missed
    from app.domain.weather import Place
    from app.ports.host_status import HostStatusPort
    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.weather import WeatherPort

    Source = Callable[[], Awaitable[str | None]]

STALE_REPORT = timedelta(hours=1)  # the alert loop checks every 10 minutes
LONG_NOTICE = 200
MISSED_CHARS = 300  # one longer than the whole answer would never count as heard


class AnythingToKnow:
    def __init__(
        self,
        sources: Sequence[Source],
        *,
        log: LoggerPort,
        said: Callable[[str], Awaitable[None]] | None = None,
        timeout: float = SECTION_TIMEOUT,
        phrases: Phrases | None = None,
    ) -> None:
        self._sources = tuple(sources)
        self._log = log
        self._said = said
        self._timeout = timeout
        self._phrases = phrases or Phrases()

    async def compose(self) -> str:
        """`said` gets the final text, so only what is really in it is forgotten."""
        parts = await asyncio.gather(*(self._guarded(s()) for s in self._sources))
        text = cap(" ".join(p for p in parts if p)) or self._phrases.say("nothing_new")
        if self._said is not None:
            await self._guarded(self._said(text))
        return text

    async def _guarded[T](self, call: Awaitable[T]) -> T | None:
        try:
            return await asyncio.wait_for(call, self._timeout)
        except Exception as exc:
            self._log.warning("anything.source_failed", error=type(exc).__name__)
            return None


def unless_muted(desk: NoticeDesk, kind: str, source: Source) -> Source:
    async def read() -> str | None:
        return None if await desk.is_muted(kind) else await source()

    return read


def broken_now(
    diagnostics: Diagnostics, clock: Callable[[], datetime], *, skip: Collection[str] = ()
) -> Source:
    """From the last report only: a fresh check can take as long as this whole answer."""

    async def read() -> str | None:
        report = diagnostics.latest()
        if report is None or clock() - report.checked_at > STALE_REPORT:
            return None
        bad = tuple(
            c for c in report.checks if c.status in ("error", "degraded") and c.key not in skip
        )
        return summarize(bad) if bad else None

    return read


def server_now(port: HostStatusPort, clock: Callable[[], datetime]) -> Source:
    async def read() -> str | None:
        report = await server_report(port, clock())
        return None if report.ok else report.summary

    return read


def rain_today(
    weather: WeatherPort, home: Callable[[], Awaitable[Place]], clock: Callable[[], datetime]
) -> Source:
    async def read() -> str | None:
        forecast = await weather.forecast(await home())
        now = clock()
        day = next((d for d in forecast.days if d.day == now.date()), None)
        if day is None or day.rain_chance < RAIN_WARNING:
            return None
        hour = timedelta(hours=1)
        left = [h for h in forecast.hours if h.time.date() == now.date() and h.time > now - hour]
        wet = next((h for h in left if h.rain_chance >= RAIN_WARNING), None)
        if left and wet is None:  # it already rained
            return None
        at = f", mais provável {spoken_time(wet.time)}" if wet else ""
        return f"Hoje, chance de chuva de {day.rain_chance} por cento{at}."

    return read


def holiday_ahead(holidays: HolidayCalendar, clock: Callable[[], datetime]) -> Source:
    async def read() -> str | None:
        found = await holidays.upcoming(HOLIDAY_AHEAD_DAYS)
        return holiday_line(found[0], clock().date()) if found else None

    return read


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


def _short(text: str) -> str:
    if len(text) <= MISSED_CHARS:
        return text
    return text[: MISSED_CHARS - 1].rsplit(" ", 1)[0].rstrip(" ,;:")


def _missed_sentence(missed: Missed, now: datetime) -> str:
    """Says the day of an old one: "vence hoje" from yesterday is not true today."""
    day = missed.at.astimezone(now.tzinfo).date()
    ago = (now.date() - day).days
    when = "" if ago <= 0 else "Ontem: " if ago == 1 else f"Dia {day.day}: "
    return when + _sentence(_short(missed.text))


class HeldAndMissed:
    """Held notices are only read; missed ones are forgotten once they were in the answer."""

    def __init__(
        self, desk: NoticeDesk, store: ReminderStorePort, clock: Callable[[], datetime]
    ) -> None:
        self._desk = desk
        self._store = store
        self._clock = clock

    async def read(self) -> str | None:
        now = self._clock()
        missed = [_missed_sentence(m, now) for m in await self._missed()]
        # a long one must not cut off the short ones
        said = sorted(missed + await self._held(now), key=lambda s: len(s) > LONG_NOTICE)
        return f"Avisos que ficaram: {' '.join(said)}" if said else None

    async def said(self, text: str) -> None:
        now = self._clock()
        heard = [m for m in await self._missed() if _missed_sentence(m, now) in text]
        if heard:
            await self._desk.take_missed(heard)

    async def _missed(self) -> list[Missed]:
        return [m for m in await self._desk.missed_items() if not await self._muted(m.kind)]

    async def _held(self, now: datetime) -> list[str]:
        ids = await self._desk.held()
        return [
            _sentence(r.text)
            for r in await self._store.all()
            # a question is asked when its time comes; a "sim" to it now would not count
            if r.id in ids
            and not r.ask
            and not r.is_expired(now)
            and not (r.id.startswith(AUTO_PREFIX) and await self._muted(kind_of(r.id)))
        ]

    async def _muted(self, kind: str) -> bool:
        return bool(kind) and await self._desk.is_muted(kind)
