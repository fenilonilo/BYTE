from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.exceptions import DomainError
from app.domain.routine import render_routine, week_start

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime

    from app.ports.logger import LoggerPort
    from app.ports.routine_source import RoutineSourcePort

WINDOW_DAYS = 14  # this week and the next: the planner writes next week on Sunday


class RoutineSync:
    """Copies the owner's Notion planning into a Markdown document the knowledge indexer reads.

    Plain HTTP and string formatting: no model call, no tokens. Embedding happens later, locally,
    and only when the text changed."""

    def __init__(
        self,
        source: RoutineSourcePort,
        save: Callable[[str], None],
        clock: Callable[[], datetime],
        log: LoggerPort,
    ) -> None:
        self._source = source
        self._save = save
        self._clock = clock
        self._log = log

    async def sync(self) -> None:
        monday = week_start(self._clock().date())
        notes, tasks = await asyncio.gather(
            self._source.notes(),
            self._source.tasks(monday, monday + timedelta(days=WINDOW_DAYS)),
        )
        await asyncio.to_thread(self._save, render_routine(notes, tasks))
        self._log.info("routine.synced", tasks=len(tasks))


async def run_routine_sync(
    sync: RoutineSync,
    every: float,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Background loop of the lifespan: sync now, then every `every` seconds. A Notion outage
    keeps the last copy: Byte answers from it and the next round tries again."""
    while True:
        try:
            await sync.sync()
        except DomainError as exc:
            log.warning("routine.sync_failed", error=type(exc).__name__)
        await sleep(every)
