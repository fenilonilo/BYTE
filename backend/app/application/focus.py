from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast

from app.domain.exceptions import ReminderNotFoundError
from app.domain.phrases import Phrases
from app.domain.reminders import FOCUS_PREFIX, Reminder, ReminderKind

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.state import StatePort

_STATE = "focus"
# under the desk's timeout: a slow read here must not drop the quiet hours too
READ_TIMEOUT = 2.0
END_LINE_VALID = timedelta(minutes=10)  # also what a server that was off may still say


class Focus:
    """The one focus running, if any. Its end line is a reminder, so it survives a restart."""

    def __init__(
        self,
        state: StatePort,
        clock: Callable[[], datetime],
        *,
        reminders: ReminderStorePort,
        log: LoggerPort,
        phrases: Phrases | None = None,
    ) -> None:
        self._state = state
        self._clock = clock
        self._reminders = reminders
        self._log = log
        self._phrases = phrases or Phrases()
        self._lock = asyncio.Lock()

    async def start(self, minutes: int) -> datetime:
        """Replaces a running one; returns when it ends."""
        async with self._lock:
            until = self._clock() + timedelta(minutes=minutes)
            await self._drop_end_lines()
            await self._reminders.put(
                Reminder(
                    # never the same id twice: a device skips the one it played last
                    f"{FOCUS_PREFIX}{int(until.timestamp())}",
                    self._phrases.say("focus_done"),
                    until,
                    ReminderKind.REMINDER,
                    until + END_LINE_VALID,
                )
            )
            await self._state.write(_STATE, {"until": until.isoformat()})
            return until

    async def stop(self) -> bool:
        """False when none was running."""
        async with self._lock:
            running = await self.until() is not None
            await self._drop_end_lines()
            await self._state.write(_STATE, {})
            return running

    async def until(self) -> datetime | None:
        """Never raises: the notice gate and the screens must always get an answer."""
        try:
            data = await asyncio.wait_for(self._state.read(_STATE), READ_TIMEOUT)
            if "until" not in data:
                return None
            until = datetime.fromisoformat(cast("str", data["until"]))
            return until if self._clock() < until else None
        except Exception as exc:
            self._log.error("focus.read_failed", error=type(exc).__name__)
            return None

    async def _drop_end_lines(self) -> None:
        for reminder in await self._reminders.all():
            if reminder.id.startswith(FOCUS_PREFIX):
                with contextlib.suppress(ReminderNotFoundError):
                    await self._reminders.remove(reminder.id)
