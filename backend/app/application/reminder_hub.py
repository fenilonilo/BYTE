from __future__ import annotations

import asyncio
import contextlib
from abc import ABC, abstractmethod
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.voice_message import VoiceMessages
from app.domain.briefing import cap
from app.domain.exceptions import ReminderNotFoundError, SpeechError
from app.domain.notices import NoticeClass, NoticeContext, Route, merged, notice_class, route
from app.domain.phrases import Phrases
from app.domain.reminders import (
    AUTO_PREFIX,
    CALENDAR_PREFIX,
    HELD_PREFIX,
    PARCEL_PREFIX,
    ReminderKind,
    calendar_warnings,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime

    from app.application.notice_desk import NoticeDesk
    from app.domain.reminders import Reminder
    from app.ports.calendar import CalendarPort
    from app.ports.logger import LoggerPort
    from app.ports.push import PushPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.speech import SpeechPort

CALENDAR_LEAD = timedelta(minutes=10)
DESK_TIMEOUT = 5.0
PUSH_TIMEOUT = 30.0
_OPEN = NoticeContext(quiet=False, talking=False, away=False, spontaneous_today=0)

# one minute of PCM16 mono 24 kHz: the board drops a longer frame without an ack, so it is resent
MAX_FRAME_BYTES = 24_000 * 2 * 60


class ReminderListener(ABC):
    """The voice device's notification link (a WebSocket in production)."""

    @abstractmethod
    async def push(self, reminder: Reminder, audio: bytes) -> None:
        """Deliver one reminder. Must not raise: a dead link just never acks."""


class ReminderHub:
    """Fires due reminders at the connected device; a reminder leaves the store only on ack.

    Pure code on purpose: firing a reminder never calls the model."""

    def __init__(
        self,
        store: ReminderStorePort,
        speech: SpeechPort,
        calendar: CalendarPort,
        log: LoggerPort,
        *,
        phone: PushPort | None = None,
        push_after: timedelta = timedelta(seconds=60),
        desk: NoticeDesk | None = None,
        asked: Callable[[str], Awaitable[None]] | None = None,
        phrases: Phrases | None = None,
        alarm_speech: SpeechPort | None = None,
    ) -> None:
        self._store = store
        self._speech = speech
        self._alarm_speech = alarm_speech or speech  # an alarm must not wait for a network
        self._calendar = calendar
        self._log = log
        self.voice = VoiceMessages(log)
        self._phone = phone
        self._push_after = push_after
        self._phone_retry: dict[str, datetime] = {}
        self._listener: ReminderListener | None = None
        self._sent: set[str] = set()
        # ponytail: in memory, so a restart inside the 10-minute window repeats a warning once
        self._warned: set[str] = set()
        self._desk = desk
        self._phrases = phrases or Phrases()
        self._asked = asked  # the question was heard or reached the phone
        self._desk_errors: set[str] = set()
        # ponytail: in memory, so a restart may text an away owner the same reminder twice
        self._copied: set[str] = set()
        self._uncopied: dict[str, Reminder] = {}  # outlives the speaker's ack
        self._released = 0  # spontaneous notices let out by this tick, not yet in the count
        # a device connecting ticks too: two ticks at once would merge the same notices twice
        self._ticking = asyncio.Lock()

    @property
    def linked(self) -> bool:
        return self._listener is not None

    def attach(self, listener: ReminderListener) -> None:
        self._listener = listener
        self._sent.clear()  # whatever the last link never acked goes out again

    def detach(self, listener: ReminderListener) -> None:
        if self._listener is listener:
            self._listener = None
            self._sent.clear()  # never acked by the link that left: the phone may take it

    async def tick(self, now: datetime) -> None:
        async with self._ticking:
            self._desk_errors.clear()
            self._released = 0
            ctx = _OPEN
            if self._desk is not None:
                ctx = await self._ask(self._desk.context(), _OPEN)
            # alarms before anything that can be slow
            await self._fire_due(ctx, now, alarms=True)
            await self._send_voice(ctx, now)
            if self._desk is not None:
                await self._sweep(self._desk, now)
                await self._merge(self._desk, ctx, now)
            for reminder in tuple(self._uncopied.values()):
                await self._copy(reminder, now)
            await self._fire_due(ctx, now, alarms=False)

    async def _fire_due(self, ctx: NoticeContext, now: datetime, *, alarms: bool) -> None:
        # questions last: the answer window opens on the last thing said. The owner's go
        # first, so the end of a focus is said before what it held
        for reminder in sorted(
            await self._store.all(),
            key=lambda r: (r.ask, notice_class(r) is not NoticeClass.OWNER),
        ):
            if (reminder.kind is ReminderKind.ALARM) is not alarms:
                continue
            if reminder.is_expired(now):
                await self.forget(reminder.id)
            elif reminder.is_due(now) and await self._stored(reminder):
                await self._fire(reminder, ctx, now)

    async def _send_voice(self, ctx: NoticeContext, now: datetime) -> None:
        if self._listener is None:
            self.voice.expire(now)
            return
        found = self.voice.next(now, ctx, self._sent)
        if found is None:
            return
        reminder, audio = found
        self._sent.add(reminder.id)
        await self._push(self._listener, reminder, audio)
        self._log.info("reminders.sent", reminder_id=reminder.id)

    async def _stored(self, reminder: Reminder) -> bool:
        """An ack can land at any await: what it removed must not be said again."""
        return reminder in await self._store.all()

    async def ack(self, reminder_id: str) -> None:
        if self.voice.ack(reminder_id):
            self._sent.discard(reminder_id)
            self._log.info("reminders.acked", reminder_id=reminder_id)
            return
        if self._desk is not None and reminder_id.startswith((AUTO_PREFIX, PARCEL_PREFIX)):
            for reminder in await self._store.all():
                if reminder.id == reminder_id:
                    await self._ask(self._desk.delivered(reminder), None)
        await self._delivered(reminder_id)
        self._log.info("reminders.acked", reminder_id=reminder_id)

    async def _ask[T](self, call: Awaitable[T], default: T) -> T:
        """The desk only ever adds restraint: when it fails, Byte speaks as it did without it."""
        try:
            return await asyncio.wait_for(call, DESK_TIMEOUT)
        except Exception as exc:
            error = type(exc).__name__
            if error not in self._desk_errors:
                self._desk_errors.add(error)
                self._log.error("notices.desk_failed", error=error)
            return default

    async def _sweep(self, desk: NoticeDesk, now: datetime) -> None:
        """Moves to the missed list what will never be spoken."""
        for reminder in await self._store.all():
            if notice_class(reminder) is NoticeClass.OWNER or not await self._stored(reminder):
                continue
            if reminder.is_expired(now):  # sent but never acked is not delivered
                await self._ask(desk.missed(reminder), None)
                await self.forget(reminder.id)
            elif (
                reminder.id not in self._sent
                and reminder.is_due(now)
                and await self._ask(desk.silenced(reminder), False)
                and await self._miss(desk, reminder)
            ):
                await self.forget(reminder.id)

    async def _miss(self, desk: NoticeDesk, reminder: Reminder) -> bool:
        async def record() -> bool:
            await desk.missed(reminder)
            return True

        done = await self._ask(record(), False)
        if done:
            self._log.info(
                "notices.missed", reminder_id=reminder.id, notice=notice_class(reminder).value
            )
        return done

    async def _merge(self, desk: NoticeDesk, ctx: NoticeContext, now: datetime) -> None:
        """Two or more notices held until now are said as one."""
        held = await self._ask(desk.held(), frozenset[str]())
        batch: list[Reminder] = []
        spontaneous = 0
        for reminder in await self._store.all():
            if (
                reminder.id not in held
                or reminder.id in self._sent
                or reminder.id.startswith(HELD_PREFIX)  # already a merge: it waits as it is
                or reminder.ask  # inside a merge it could not be answered
                or not reminder.is_due(now)
                or self._route(reminder, ctx, spontaneous) is Route.HOLD
            ):
                continue
            batch.append(reminder)
            spontaneous += notice_class(reminder) is NoticeClass.SPONTANEOUS
        if len(batch) < 2:  # noqa: PLR2004 - one alone goes out as it is
            return
        one = merged(tuple(batch), now, self._phrases.say("held"))
        await self._store.put(one)  # before the originals go: a crash must not lose them
        for reminder in batch:
            if reminder.text.rstrip(" .") not in one.text:  # cut off by the spoken limit
                await self._ask(desk.missed(reminder), None)
            await self._ask(desk.delivered(reminder), None)
            await self.forget(reminder.id)
        self._released += spontaneous
        self._log.info("notices.merged", reminder_id=one.id, count=len(batch))

    def _route(self, reminder: Reminder, ctx: NoticeContext, extra: int) -> Route:
        used = (
            ctx.spontaneous_today
            + extra
            + sum(i.startswith(AUTO_PREFIX) for i in self._sent)  # out, not yet acked
        )
        path = route(reminder, replace(ctx, spontaneous_today=used))
        return Route.HOLD if path is Route.PHONE and self._phone is None else path

    async def _fire(self, reminder: Reminder, ctx: NoticeContext, now: datetime) -> None:
        cls = notice_class(reminder)
        # nobody is home to hear it: the owner's own also go to the phone, once
        copy = ctx.away and cls is NoticeClass.OWNER
        if reminder.id in self._sent:  # a device that got it is still playing it
            if copy:
                await self._copy(reminder, now)
            return
        path = self._route(reminder, ctx, self._released)
        if path is Route.HOLD:
            if await self._hold(reminder):
                return
            path = Route.DELIVER
        if self._phone is not None and path is Route.PHONE:
            await self._to_phone(self._phone, reminder, now, path)
        elif self._listener is not None:
            self._sent.add(reminder.id)
            await self._say(self._listener, reminder)
            self._log.info(
                "reminders.sent", reminder_id=reminder.id, notice=cls.value, route=path.value
            )
            if copy:
                await self._copy(reminder, now)
        elif (
            self._phone is not None
            and reminder.phone_fallback
            and reminder.at + self._push_after <= now
        ):
            await self._to_phone(self._phone, reminder, now, path)

    async def _say(self, listener: ReminderListener, reminder: Reminder) -> None:
        await self._push(listener, reminder, await self._voice(reminder))

    async def _push(self, listener: ReminderListener, reminder: Reminder, audio: bytes) -> None:
        try:  # a half-open link must not stall every other notice
            await asyncio.wait_for(listener.push(reminder, audio), PUSH_TIMEOUT)
        except TimeoutError:
            self._log.warning("reminders.send_timeout", reminder_id=reminder.id)

    async def _hold(self, reminder: Reminder) -> bool:
        """False when it cannot be recorded."""
        if self._desk is None:
            return False
        new = await self._ask(self._desk.hold(reminder.id), None)
        if new:
            self._log.info(
                "notices.held",
                reminder_id=reminder.id,
                notice=notice_class(reminder).value,
                route=Route.HOLD.value,
            )
        return new is not None

    async def _copy(self, reminder: Reminder, now: datetime) -> None:
        if (
            self._phone is None
            or not reminder.phone_fallback
            or reminder.id in self._copied
            or self._phone_retry.get(reminder.id, now) > now
        ):
            return
        urgent = reminder.kind is ReminderKind.ALARM
        if await self._phone.send(
            "Byte", reminder.text, "urgent" if urgent else "default", "agenda"
        ):
            self._copied.add(reminder.id)
            self._uncopied.pop(reminder.id, None)
            self._log.info("reminders.copied", reminder_id=reminder.id)
        else:
            self._uncopied[reminder.id] = reminder
            self._phone_retry[reminder.id] = now + self._push_after
            self._log.warning("reminders.push_failed", reminder_id=reminder.id)

    async def _delivered(self, reminder_id: str) -> None:
        if reminder_id.startswith(CALENDAR_PREFIX):
            self._warned.add(reminder_id)
        if self._asked is not None and reminder_id.startswith(AUTO_PREFIX):
            await self._ask(self._asked(reminder_id), None)
        await self.forget(reminder_id)

    async def _to_phone(
        self, phone: PushPort, reminder: Reminder, now: datetime, path: Route
    ) -> None:
        """No device took it in time (away from home): tell the phone, once it gets through."""
        if reminder.id in self._copied:  # the phone already has it
            await self._delivered(reminder.id)
            return
        if self._phone_retry.get(reminder.id, now) > now:
            return
        urgent = reminder.kind is ReminderKind.ALARM
        if await phone.send("Byte", reminder.text, "urgent" if urgent else "default", "agenda"):
            spontaneous = notice_class(reminder) is NoticeClass.SPONTANEOUS
            if self._desk is not None and (spontaneous or reminder.id.startswith(PARCEL_PREFIX)):
                await self._ask(self._desk.delivered(reminder), None)
                self._released += spontaneous
            self._uncopied.pop(reminder.id, None)
            await self._delivered(reminder.id)
            self._log.info(
                "reminders.pushed",
                reminder_id=reminder.id,
                notice=notice_class(reminder).value,
                route=path.value,
            )
        else:  # keep it: the device still says it on reconnect; the phone is retried later
            self._phone_retry[reminder.id] = now + self._push_after
            self._log.warning("reminders.push_failed", reminder_id=reminder.id)

    async def sync_calendar(self, now: datetime) -> None:
        """Recompute warnings from the calendar, which stays the source of truth."""
        today = now.date()
        events = (
            *await self._calendar.list_events(today),
            *await self._calendar.list_events(today + timedelta(days=1)),
        )
        fresh = {w.id: w for w in calendar_warnings(events, CALENDAR_LEAD) if not w.is_expired(now)}
        self._warned &= fresh.keys()
        stored = {r.id for r in await self._store.all() if r.is_calendar}
        for stale in stored - fresh.keys():
            await self.forget(stale)
        for wid in fresh.keys() - stored - self._warned:
            await self._store.put(fresh[wid])

    async def _voice(self, reminder: Reminder) -> bytes:
        speech = self._alarm_speech if reminder.kind is ReminderKind.ALARM else self._speech
        try:
            text = reminder.text
            audio = await speech.synthesize(text)
            for _ in range(2):
                if len(audio) <= MAX_FRAME_BYTES:
                    break
                # 5 % margin: speech does not take the same time for every character
                text = cap(text, len(text) * MAX_FRAME_BYTES // len(audio) * 95 // 100)
                audio = await speech.synthesize(text)
            return audio[:MAX_FRAME_BYTES]
        except SpeechError as exc:
            # a beep without words beats a silent reminder
            self._log.warning("reminders.speech_failed", error=type(exc.__cause__).__name__)
            return b""

    async def forget(self, reminder_id: str) -> None:
        """It will never be said: out of the store and of what the desk holds."""
        self._sent.discard(reminder_id)
        if reminder_id not in self._uncopied:
            self._phone_retry.pop(reminder_id, None)
        self._copied.discard(reminder_id)
        with contextlib.suppress(ReminderNotFoundError):
            await self._store.remove(reminder_id)
        if self._desk is not None and reminder_id in await self._ask(
            self._desk.held(), frozenset[str]()
        ):
            await self._ask(self._desk.unhold(reminder_id), None)
