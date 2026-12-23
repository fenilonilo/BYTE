"""The one small thing every screen draws: mood, focus and attention."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.host_status import problems
from app.domain.mood import Mood, mood
from app.domain.weekly import streak_days

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping
    from datetime import datetime

    from app.ports.host_status import HostStatusPort
    from app.ports.logger import LoggerPort
    from app.ports.routine_source import RoutineSourcePort

PUSH_EVERY_SECONDS = 5.0  # one small state file per check
INPUTS_EVERY_SECONDS = 600.0
INPUT_TIMEOUT = 10.0
SEND_TIMEOUT = 5.0  # a dead screen must not hold its socket against an alarm
# one page of Notion tasks, and enough task days for a streak of 7
STREAK_WINDOW = timedelta(days=13)


class Attention:
    """The one "something finished or failed" mark, newest wins. In memory only."""

    def __init__(self) -> None:
        self.value: str | None = None

    def mark(self, who: str) -> None:
        self.value = who

    def clear(self, who: str | None = None) -> None:
        """Only `who`'s mark; None clears any."""
        if who is None or self.value == who:
            self.value = None


@dataclass(frozen=True, slots=True)
class Status:
    mood: Mood
    focus_until: datetime | None
    attention: str | None

    def payload(self) -> dict[str, str | None]:
        until = self.focus_until
        return {
            "mood": self.mood.value,
            "focus_until": None if until is None else until.isoformat(),
            "attention": self.attention,
        }


class StatusListener(ABC):
    """One screen's link."""

    @abstractmethod
    async def status(self, payload: Mapping[str, str | None]) -> None:
        """Deliver it. A dead link just drops it."""


class StatusHub:
    """Pushes the status to each screen on connect and when it changed for that screen.

    Mood inputs are cached by `refresh`, so no push and no request ever waits on a vendor."""

    def __init__(
        self,
        focus_until: Callable[[], Awaitable[datetime | None]],
        clock: Callable[[], datetime],
        log: LoggerPort,
        *,
        streak: Callable[[], Awaitable[int]] | None = None,
        trouble: Callable[[], Awaitable[bool]] | None = None,
        attention: Attention | None = None,
    ) -> None:
        self._attention = attention or Attention()
        self._focus_until = focus_until
        self._clock = clock
        self._log = log
        self._streak = streak
        self._trouble = trouble
        self._streak_days = 0
        self._server_trouble = False
        self._told: dict[StatusListener, dict[str, str | None] | None] = {}

    async def current(self) -> Status:
        try:
            until = await self._focus_until()
        except Exception as exc:
            self._log.error("status.focus_failed", error=type(exc).__name__)
            until = None
        now = mood(
            self._clock(), streak_days=self._streak_days, server_trouble=self._server_trouble
        )
        return Status(now, until, attention=self._attention.value)

    async def send(self, listener: StatusListener) -> None:
        """A screen connected: it gets the status now, and every change from here on."""
        self._told[listener] = None
        await self._tell(listener, (await self.current()).payload())

    def detach(self, listener: StatusListener) -> None:
        self._told.pop(listener, None)

    async def tick(self) -> None:
        payload = (await self.current()).payload()
        stale = [listener for listener, told in self._told.items() if told != payload]
        await asyncio.gather(*(self._tell(listener, payload) for listener in stale))

    async def refresh(self) -> None:
        self._streak_days, self._server_trouble = await asyncio.gather(
            self._read("streak", self._streak, 0), self._read("server", self._trouble, False)
        )

    async def _read[T](self, name: str, source: Callable[[], Awaitable[T]] | None, default: T) -> T:
        if source is None:
            return default
        try:
            return await asyncio.wait_for(source(), INPUT_TIMEOUT)
        except Exception as exc:
            self._log.warning("status.input_failed", source=name, error=type(exc).__name__)
            return default

    async def _tell(self, listener: StatusListener, payload: dict[str, str | None]) -> None:
        try:
            await asyncio.wait_for(listener.status(payload), SEND_TIMEOUT)
        except Exception as exc:  # told stays behind: the next tick tries again
            self._log.warning("status.send_failed", error=type(exc).__name__)
            return
        if listener in self._told:
            self._told[listener] = payload


def study_streak(
    notion: RoutineSourcePort, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[int]]:
    """The weekly report's streak, over more than the running week."""

    async def read() -> int:
        today = clock().date()
        tasks = await notion.tasks(today - STREAK_WINDOW, today + timedelta(days=1))
        # today still unfinished must not hide yesterday's streak until the evening
        return max(streak_days(tasks, today), streak_days(tasks, today - timedelta(days=1)))

    return read


def server_trouble(
    host: HostStatusPort, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[bool]]:
    """A snapshot that cannot be read raises: unknown is not trouble."""

    async def read() -> bool:
        return bool(problems(await host.read(), clock()))

    return read


async def run_status(
    hub: StatusHub,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: push what changed."""
    while True:
        try:
            await hub.tick()
        except Exception as exc:
            log.error("status.loop_failed", error=type(exc).__name__)
        await sleep(PUSH_EVERY_SECONDS)


async def run_status_inputs(
    hub: StatusHub,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: read the mood's inputs, apart from the pushes."""
    while True:
        try:
            await hub.refresh()
        except Exception as exc:
            log.error("status.inputs_failed", error=type(exc).__name__)
        await sleep(INPUTS_EVERY_SECONDS)
