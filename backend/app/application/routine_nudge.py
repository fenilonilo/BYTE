from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.briefing import POLL_SECONDS
from app.domain.briefing import cap
from app.domain.reminders import NUDGE_PREFIX, Reminder, ReminderKind
from app.domain.routine import nudge_text

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime, time

    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_source import RoutineSourcePort

VALID_FOR = timedelta(hours=1)  # a nudge heard after that is stale


async def run_routine_nudge(
    source: RoutineSourcePort,
    store: ReminderStorePort,
    at: time,
    clock: Callable[[], datetime],
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: once a day at `at`, speak what is still Planejada today. No model call."""
    done: set[str] = set()
    while True:
        try:
            await _fire_if_due(source, store, at, clock(), done)
        except Exception as exc:  # Notion or the store may be down; retry on the next poll
            log.error("routine_nudge.failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)


async def _fire_if_due(
    source: RoutineSourcePort,
    store: ReminderStorePort,
    at: time,
    now: datetime,
    done: set[str],
) -> None:
    rid = f"{NUDGE_PREFIX}{now.date().isoformat()}"
    start = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    if rid in done or not start <= now < start + VALID_FOR:
        return
    if any(r.id == rid for r in await store.all()):
        done.add(rid)
        return
    today = now.date()
    text = nudge_text(await source.tasks(today, today + timedelta(days=1)))
    done.add(rid)  # after the read: a Notion failure is retried while the window is open
    if text:
        await store.put(Reminder(rid, cap(text), now, ReminderKind.REMINDER, now + VALID_FOR))
