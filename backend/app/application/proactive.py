"""What Byte brings up by itself, always from plain code: firing never calls the model."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime

    from app.application.notice_desk import NoticeDesk
    from app.application.questions import Questions
    from app.domain.reminders import Reminder
    from app.ports.logger import LoggerPort
    from app.ports.reminders import ReminderStorePort

POLL_SECONDS = 60.0
TRIGGER_TIMEOUT = 8.0


class Trigger(ABC):
    """One reason to speak. `kind` is what "menos disso" silences."""

    kind: str

    @abstractmethod
    async def check(self, now: datetime) -> Reminder | None:
        """The notice due at `now`, id `auto-<kind>-<occasion>`; the same one until it changes."""

    async def ask(self, reminder: Reminder) -> None:
        """Register the question a reminder with `ask` carries, before it is stored."""
        return


async def _put(
    trigger: Trigger, reminder: Reminder, store: ReminderStorePort, log: LoggerPort
) -> None:
    if reminder.ask:
        await trigger.ask(reminder)
    await store.put(reminder)
    log.info("proactive.fired", reminder_id=reminder.id)


async def _fire(
    trigger: Trigger,
    store: ReminderStorePort,
    desk: NoticeDesk,
    *,
    now: datetime,
    log: LoggerPort,
    fired: set[str],
    questions: Questions,
    asking: asyncio.Lock,
) -> None:
    if await desk.is_muted(trigger.kind):
        return
    reminder = await trigger.check(now)
    if reminder is None or reminder.id in fired or await desk.fired(reminder.id):
        return
    # asking again would forget that the owner already heard it
    if all(r.id != reminder.id for r in await store.all()):
        if not reminder.ask:
            await _put(trigger, reminder, store, log)
        else:
            async with asking:  # the triggers run at once: two must not both find it free
                # the store first: an ack marks the question heard before removing it
                busy = any(r.ask for r in await store.all()) or await questions.pending()
                if busy:
                    return  # not fired: offered again while its window lasts
                await _put(trigger, reminder, store, log)
    fired.add(reminder.id)  # even if the state cannot be written
    await desk.remember_fired(reminder.id)


async def run_proactive(
    triggers: Sequence[Trigger],
    store: ReminderStorePort,
    desk: NoticeDesk,
    log: LoggerPort,
    *,
    questions: Questions,
    clock: Callable[[], datetime],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: ask every trigger, each on its own."""
    fired: set[str] = set()
    asking = asyncio.Lock()

    async def guarded(trigger: Trigger) -> None:
        try:
            await asyncio.wait_for(
                _fire(
                    trigger,
                    store,
                    desk,
                    now=clock(),
                    log=log,
                    fired=fired,
                    questions=questions,
                    asking=asking,
                ),
                TRIGGER_TIMEOUT,
            )
        except Exception as exc:  # a source that is down silences only its own trigger
            log.error("proactive.failed", kind=trigger.kind, error=type(exc).__name__)

    while True:
        await asyncio.gather(*(guarded(t) for t in triggers))
        await sleep(POLL_SECONDS)
