"""What the owner asked for and when, kept 14 days: only the action, the device and on/off."""

from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, cast

from app.application.block_alerts import SCENE_USER as BLOCKS_USER
from app.application.scheduled_actions import SCHEDULER
from app.application.tools.args import same
from app.application.triggers import SCENE_USER as PRESENCE_USER
from app.domain.habits import SPREAD, Entry, Habit, apart, reduce_call

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from app.ports.logger import LoggerPort
    from app.ports.state import StatePort

_STATE = "habits"  # {"entries": [[action, device, on, at]], "refused": [[..., "HH:MM", until]]}
_IGNORED = frozenset({SCHEDULER, BLOCKS_USER, PRESENCE_USER})
KEPT = timedelta(days=14)
MOST = 500
REFUSED_FOR = timedelta(days=30)
REFUSED_NEAR = SPREAD + 10  # the median drifts a few minutes from one day to the next
FLUSH_SECONDS = 60.0


class HabitLog:
    """Notes in memory and writes later, so a tool never waits for the disk."""

    def __init__(self, state: StatePort, clock: Callable[[], datetime], log: LoggerPort) -> None:
        self._state = state
        self._clock = clock
        self._log = log
        self._new: list[Entry] = []
        self._lock = asyncio.Lock()

    def note(self, tool: str, args: Mapping[str, object], conversation_id: str) -> None:
        if conversation_id in _IGNORED or (key := reduce_call(tool, args)) is None:
            return
        self._new = [*self._new, Entry(*key, self._clock())][-MOST:]

    async def entries(self) -> list[Entry]:
        return self._kept(_decode(await self._state.read(_STATE)) + self._new)

    async def flush(self) -> None:
        """Never raises; what could not be written waits for the next time."""
        try:
            async with self._lock:
                new = list(self._new)
                data = await self._state.read(_STATE)
                kept = [_row(e) for e in self._kept(_decode(data) + new)]
                updated = {**data, "entries": kept}
                if "refused" in data:
                    updated["refused"] = self._alive(data)
                if updated != {"entries": [], **data}:
                    await self._state.write(_STATE, updated)
                self._new = [e for e in self._new if all(e is not n for n in new)]
        except Exception as exc:
            self._log.warning("habits.write_failed", error=type(exc).__name__)

    async def refuse(self, habit: Habit, lasting: timedelta = REFUSED_FOR) -> None:
        now = self._clock()
        until = (now + lasting).isoformat()
        row = [habit.action, habit.device, habit.on, habit.at.isoformat("minutes"), until]
        async with self._lock:
            data = await self._state.read(_STATE)
            await self._state.write(_STATE, {**data, "refused": [*self._alive(data), row]})

    async def refused(self, habit: Habit) -> bool:
        now = self._clock()
        return any(
            (action, on) == (habit.action, habit.on)
            and same(device, habit.device)
            and apart(time.fromisoformat(at), habit.at) <= REFUSED_NEAR
            and now < datetime.fromisoformat(until)
            for action, device, on, at, until in _refused(await self._state.read(_STATE))
        )

    def _alive(self, data: Mapping[str, object]) -> list[tuple[str, str, bool, str, str]]:
        now = self._clock()
        return [r for r in _refused(data) if now < datetime.fromisoformat(r[4])]

    def _kept(self, entries: list[Entry]) -> list[Entry]:
        now = self._clock()
        return [e for e in entries if now - e.at < KEPT][-MOST:]


def _row(e: Entry) -> list[object]:
    return [e.action, e.device, e.on, e.at.isoformat()]


def _decode(data: Mapping[str, object]) -> list[Entry]:
    rows = cast("list[tuple[str, str, bool, str]]", data.get("entries", []))
    return [Entry(a, d, on, datetime.fromisoformat(at)) for a, d, on, at in rows]


def _refused(data: Mapping[str, object]) -> list[tuple[str, str, bool, str, str]]:
    return cast("list[tuple[str, str, bool, str, str]]", data.get("refused", []))


async def run_habits(
    habits: HabitLog, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
) -> None:
    """Lifespan loop: write what was noted, once more on the way out."""
    try:
        while True:
            await sleep(FLUSH_SECONDS)
            await habits.flush()
    finally:
        await habits.flush()
