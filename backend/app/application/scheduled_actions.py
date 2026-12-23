from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from app.domain.actions import Repeat, next_occurrence
from app.domain.reminders import ACTION_PREFIX, Reminder, ReminderKind
from app.domain.tools import ToolCall

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime

    from app.application.holiday_calendar import HolidayCalendar
    from app.application.tool_runner import ToolRunner
    from app.domain.actions import ScheduledAction
    from app.ports.actions import ActionStorePort
    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort

SCHEDULER = "scheduler"
POLL_SECONDS = 5.0
NOTICE_VALID_FOR = timedelta(hours=1)


class ActionScheduler:
    """Fires due device actions through the ToolRunner. Pure code: no model call."""

    def __init__(
        self,
        store: ActionStorePort,
        runner: ToolRunner,
        clock: Callable[[], datetime],
        log: LoggerPort,
        notices: ReminderStorePort | None = None,
        *,
        holidays: HolidayCalendar | None = None,
    ) -> None:
        self._store = store
        self._runner = runner
        self._clock = clock
        self._log = log
        self._notices = notices
        self._holidays = holidays

    async def tick(self) -> None:
        now = self._clock()
        for action in await self._store.all():
            if not action.is_due(now):
                continue
            try:
                await self._fire(action, now)
            except Exception as exc:  # one broken action must not stop the others
                self._log.error("actions.failed", action_id=action.id, error=type(exc).__name__)

    async def _fire(self, action: ScheduledAction, now: datetime) -> None:
        # reschedule first: a crash mid-run must never fire the action twice
        following = next_occurrence(action.at, action.repeat, now)
        if following is None:
            await self._store.remove(action.id)
        else:
            await self._store.put(replace(action, at=following))
        if action.is_stale(now):
            self._log.warning("actions.skipped_stale", action_id=action.id)
            return
        if (
            self._holidays is not None
            and action.repeat is Repeat.WEEKDAYS
            and await self._holidays.skipped(action.at.astimezone(now.tzinfo).date())
        ):
            self._log.info("actions.skipped_holiday", action_id=action.id)
            return
        call = ToolCall(id=uuid4().hex, name=action.tool, arguments=json.dumps(action.args))
        output = (await self._runner.run(call, SCHEDULER, None)).output
        ok = not output.startswith(("erro", "estado desconhecido", "needs_confirmation"))
        self._log.info("actions.fired", action_id=action.id, tool=action.tool, ok=ok)
        if ok:
            await self._announce(action, now)

    async def _announce(self, action: ScheduledAction, now: datetime) -> None:
        if self._notices is None:
            return
        notice = Reminder(
            f"{ACTION_PREFIX}{action.id}-{int(now.timestamp())}",
            f"{action.label}, como pedido.",
            now,
            ReminderKind.REMINDER,
            now + NOTICE_VALID_FOR,
        )
        await self._notices.put(notice)


async def run_actions(
    scheduler: ActionScheduler,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: poll the store and fire what is due."""
    while True:
        try:
            await scheduler.tick()
        except Exception as exc:  # the loop must outlive a failing store
            log.error("actions.loop_failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)
