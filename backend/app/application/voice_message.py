"""The owner's recording on its way to the house speaker: in memory only, never on disk."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.reminders import VOICE_PREFIX, Reminder, ReminderKind

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime

    from app.domain.notices import NoticeContext
    from app.ports.logger import LoggerPort

BYTES_PER_SECOND = 48_000  # PCM16 mono 24 kHz
MIN_BYTES = BYTES_PER_SECOND * 3 // 10
MAX_BYTES = BYTES_PER_SECOND * 30
VALID_FOR = timedelta(minutes=10)
MAX_WAITING = 5
MAX_SENDS = 2  # a device that cannot take it drops the link each time: that must not repeat


@dataclass(slots=True)
class _Message:
    reminder: Reminder
    audio: bytes
    urgent: bool
    sends: int = 0


class VoiceMessages:
    """Waiting recordings, oldest first; one at a time on the device."""

    def __init__(self, log: LoggerPort) -> None:
        self._log = log
        self._waiting: dict[str, _Message] = {}

    def add(self, audio: bytes, *, at: datetime, urgent: bool) -> str | None:
        """The new message's id; None when too many are waiting."""
        self.expire(at)
        if len(self._waiting) >= MAX_WAITING:
            return None
        rid = f"{VOICE_PREFIX}{secrets.token_hex(8)}"
        reminder = Reminder(
            rid, "", at, ReminderKind.REMINDER, at + VALID_FOR, phone_fallback=False
        )
        self._waiting[rid] = _Message(reminder, audio, urgent)
        self._log.info("voice_message.queued", reminder_id=rid, bytes=len(audio))
        return rid

    def next(
        self, now: datetime, ctx: NoticeContext, sent: Collection[str]
    ) -> tuple[Reminder, bytes] | None:
        """What to send now; `sent` are the ids out on the device and not yet acked."""
        self.expire(now)
        # the device plays in order: a second one in its queue would hold back an alarm
        if ctx.talking or any(rid in sent for rid in self._waiting):
            return None
        for rid, message in tuple(self._waiting.items()):
            if (ctx.quiet or ctx.focused) and not message.urgent:
                continue
            if message.sends >= MAX_SENDS:
                self._drop(rid, "unacked")
                continue
            message.sends += 1
            return message.reminder, message.audio
        return None

    def ack(self, rid: str) -> bool:
        return self._waiting.pop(rid, None) is not None

    def expire(self, now: datetime) -> None:
        for rid, message in tuple(self._waiting.items()):
            if message.reminder.is_expired(now):
                self._drop(rid, "expired")

    def _drop(self, rid: str, reason: str) -> None:
        del self._waiting[rid]
        self._log.info("voice_message.dropped", reminder_id=rid, reason=reason)
