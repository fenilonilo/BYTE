from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.exceptions import MuseError
from app.domain.muse import MuseTaskStatus
from app.domain.reminders import MUSE_PREFIX, Reminder, ReminderKind

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime

    from app.domain.muse import MuseTask
    from app.ports.logger import LoggerPort
    from app.ports.muse_queue import MuseQueuePort
    from app.ports.push import PushPort
    from app.ports.reminders import ReminderStorePort

POLL_SECONDS = 10.0
NOTICE_VALID_FOR = timedelta(hours=2)
MAX_SUMMARY = 200


def summary(text: str) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= MAX_SUMMARY else one_line[:MAX_SUMMARY] + "…"


def _message(task: MuseTask) -> tuple[str, str]:
    if task.status is MuseTaskStatus.DONE:
        return "Muse respondeu", "O Muse terminou: " + summary(task.result or "")
    if task.status is MuseTaskStatus.FAILED:
        return "Muse falhou", "O Muse não conseguiu: " + summary(task.error or "sem motivo")
    return "Muse não respondeu", "O Muse não pegou a tarefa a tempo."


class MuseHub:
    """Announces each finished Muse task once: by voice and on the phone."""

    def __init__(
        self,
        queue: MuseQueuePort,
        reminders: ReminderStorePort,
        push: PushPort | None,
        clock: Callable[[], datetime],
        log: LoggerPort | None = None,
    ) -> None:
        self._queue = queue
        self._reminders = reminders
        self._push = push
        self._clock = clock
        self._log = log
        self._put: set[str] = set()  # one voice notice per process, even if archiving keeps failing

    async def tick(self) -> None:
        for task in await self._queue.unannounced_finished():
            try:
                await self._announce(task)
            except MuseError as exc:  # one poisoned task must not block the rest
                if self._log is not None:
                    self._log.error("muse.failed", id=task.id, error=type(exc).__name__)

    async def _announce(self, task: MuseTask) -> None:
        title, text = _message(task)
        now = self._clock()
        # the id is deterministic: a repeat after a crash replaces, never doubles
        if task.id not in self._put:
            await self._reminders.put(
                Reminder(
                    f"{MUSE_PREFIX}{task.id}",
                    text,
                    now,
                    ReminderKind.REMINDER,
                    now + NOTICE_VALID_FOR,
                    phone_fallback=False,  # the phone already gets this hub's own push
                )
            )
            self._put.add(task.id)
        # archived before the push: a failed archive retries without ever texting twice
        await self._queue.archive(task.id)
        if self._push is not None:
            await self._push.send(title, text, "default", None)


async def run_muse_hub(
    hub: MuseHub,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: poll the Muse queue; a broken queue is logged and retried."""
    while True:
        try:
            await hub.tick()
        except Exception as exc:  # never let the loop die
            log.error("muse.failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)
