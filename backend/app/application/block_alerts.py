from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from app.application.briefing import POLL_SECONDS
from app.application.tools.args import same
from app.domain.briefing import cap
from app.domain.plans import alert_text, go_card, run_session
from app.domain.reminders import BLOCK_PREFIX, Reminder, ReminderKind
from app.domain.tools import ToolCall

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime

    from app.application.holiday_calendar import HolidayCalendar
    from app.application.tool_runner import ToolRunner
    from app.domain.plans import BlockAlert
    from app.ports.logger import LoggerPort
    from app.ports.plans import PlansPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.scenes import ScenesPort

VALID_FOR = timedelta(minutes=10)  # a block alert heard later than that is stale
SCENE_FOR = {"go": "estudo", "corrida": "corrida"}
SCENE_USER = "block-alerts"


class BlockAlerts:
    """Speaks "Go em 5 minutos: dia 7, ..." before each configured block. No model call."""

    def __init__(
        self,
        alerts: Sequence[BlockAlert],
        plans: PlansPort,
        store: ReminderStorePort,
        clock: Callable[[], datetime],
        log: LoggerPort,
        *,
        scenes: ScenesPort | None = None,
        runner: ToolRunner | None = None,
        holidays: HolidayCalendar | None = None,
    ) -> None:
        self._alerts = alerts
        self._plans = plans
        self._store = store
        self._clock = clock
        self._log = log
        self._scenes = scenes
        self._runner = runner
        self._holidays = holidays
        self._done: set[str] = set()

    async def tick(self) -> None:
        now = self._clock()
        for alert in self._alerts:
            rid = f"{BLOCK_PREFIX}{alert.front}-{now.date().isoformat()}"
            start = now.replace(hour=alert.at.hour, minute=alert.at.minute, second=0, microsecond=0)
            if rid in self._done or now.weekday() not in alert.weekdays:
                continue
            if not start <= now < start + VALID_FOR:
                continue
            try:
                await self._fire(alert, rid, now, start)
            except Exception as exc:  # the plan file or the store may be down; retry next poll
                self._log.error("block_alert.failed", front=alert.front, error=type(exc).__name__)

    async def _fire(self, alert: BlockAlert, rid: str, now: datetime, start: datetime) -> None:
        if any(r.id == rid for r in await self._store.all()):
            self._done.add(rid)
            return
        if self._holidays is not None and await self._holidays.on(now.date()):
            return
        text = await self._plans.read(alert.front)
        card = (go_card if alert.front == "go" else run_session)(text, now.date())
        self._done.add(rid)  # after the read: a read failure is retried while the window is open
        if card is None:
            return
        reminder = Reminder(
            rid, cap(alert_text(card, alert.front)), now, ReminderKind.REMINDER, start + VALID_FOR
        )
        await self._store.put(reminder)
        await self._scene(alert.front)

    async def _scene(self, front: str) -> None:
        if self._scenes is None or self._runner is None:
            return
        try:
            scenes = await self._scenes.all()
            name = next((s.name for s in scenes if same(s.name, SCENE_FOR[front])), None)
            if name is not None:
                call = ToolCall(uuid4().hex, "run_scene", json.dumps({"name": name}))
                await self._runner.run(call, SCENE_USER, None)
        except Exception as exc:  # a scene is a bonus: never lose the spoken alert
            self._log.warning("block_alert.scene_failed", error=type(exc).__name__)


async def run_block_alerts(
    alerts: BlockAlerts,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: poll and fire the alerts that are due."""
    while True:
        try:
            await alerts.tick()
        except Exception as exc:
            log.error("block_alerts.loop_failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)
