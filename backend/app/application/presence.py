from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.ports.logger import LoggerPort
    from app.ports.state import StatePort

PresenceState = Literal["home", "away"]

_STATE = "presence"
STALE_AFTER = timedelta(hours=24)
# well under the hub's desk timeout: a slow read here must not drop the quiet hours too
READ_TIMEOUT = 2.0
CALLBACK_TIMEOUT = 10.0


def _fresh(data: dict[str, object], now: datetime) -> tuple[PresenceState, datetime] | None:
    """State and since; None when never reported, unreadable or older than a day."""
    try:
        state, since = data["state"], datetime.fromisoformat(cast("str", data["since"]))
        stale = now - datetime.fromisoformat(cast("str", data["seen"])) > STALE_AFTER
    except (KeyError, TypeError, ValueError):
        return None
    if stale or state not in ("home", "away"):
        return None
    return state, since


class Presence:
    """Whether the owner is home, as the phone last said. Unknown counts as home."""

    def __init__(self, state: StatePort, clock: Callable[[], datetime], log: LoggerPort) -> None:
        self._state = state
        self._clock = clock
        self._log = log
        self._lock = asyncio.Lock()
        self._callbacks: list[Callable[[bool], Awaitable[None]]] = []
        self._tasks: set[asyncio.Task[None]] = set()

    async def report(self, state: PresenceState) -> bool:
        """True when it changed. A repeat only renews the 24 h."""
        async with self._lock:
            now = self._clock()
            old = _fresh(await self._state.read(_STATE), now)
            since = old[1] if old is not None and old[0] == state else now
            await self._state.write(
                _STATE, {"state": state, "since": since.isoformat(), "seen": now.isoformat()}
            )
        return (state == "away") != (old is not None and old[0] == "away")

    async def current(self) -> tuple[PresenceState, datetime] | None:
        try:
            data = await asyncio.wait_for(self._state.read(_STATE), READ_TIMEOUT)
            return _fresh(data, self._clock())
        except Exception as exc:  # the notice gate asks: it must always get an answer
            self._log.error("presence.read_failed", error=type(exc).__name__)
            return None

    async def away(self) -> bool:
        current = await self.current()
        return current is not None and current[0] == "away"

    def on_change(self, callback: Callable[[bool], Awaitable[None]]) -> None:
        """`callback(arrived)` runs on every change."""
        self._callbacks.append(callback)

    async def announce(self, arrived: bool) -> None:
        """Starts the callbacks and returns: each is on its own from here."""
        for callback in self._callbacks:
            task = asyncio.create_task(self._run(callback, arrived))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _run(self, callback: Callable[[bool], Awaitable[None]], arrived: bool) -> None:
        try:
            await asyncio.wait_for(callback(arrived), CALLBACK_TIMEOUT)
        except Exception as exc:
            self._log.error("presence.callback_failed", error=type(exc).__name__)
