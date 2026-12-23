from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime, timedelta

    from app.domain.world import CalendarEvent

CALENDAR_PREFIX = "cal-"
BRIEFING_PREFIX = "brief-"
NUDGE_PREFIX = "nudge-"
ACTION_PREFIX = "act-"
BLOCK_PREFIX = "block-"
SAY_PREFIX = "say-"
WEEK_PREFIX = "week-"
MUSE_PREFIX = "muse-"
DOCUMENT_PREFIX = "doc-"
AUTO_PREFIX = "auto-"  # Byte's own initiative
HELD_PREFIX = "held-"  # several held notices said as one
FOCUS_PREFIX = "focus-"  # the end of a focus; the owner asked for it
VOICE_PREFIX = "voice-"  # the owner's recording; never in the reminder store
PARCEL_PREFIX = "parcel-"
PARCEL_KIND = "encomenda"  # what "menos disso" silences for them


class ReminderKind(StrEnum):
    REMINDER = "lembrete"  # spoken once
    ALARM = "alarme"  # rings until the owner stops it


@dataclass(frozen=True, slots=True)
class Reminder:
    id: str
    text: str
    at: datetime
    kind: ReminderKind
    expires_at: datetime | None = None
    phone_fallback: bool = True  # False: wait for a voice device, never text the phone
    ask: bool = False  # a question: the voice device listens for the answer after it

    def is_due(self, now: datetime) -> bool:
        return self.at <= now

    def is_expired(self, now: datetime) -> bool:
        return self.expires_at is not None and now >= self.expires_at

    @property
    def is_calendar(self) -> bool:
        return self.id.startswith(CALENDAR_PREFIX)

    @property
    def is_owned(self) -> bool:
        """Made by the owner, not derived by code (calendar warnings, the daily briefing)."""
        return not self.id.startswith(
            (
                CALENDAR_PREFIX,
                BRIEFING_PREFIX,
                ACTION_PREFIX,
                NUDGE_PREFIX,
                BLOCK_PREFIX,
                SAY_PREFIX,
                WEEK_PREFIX,
                MUSE_PREFIX,
                DOCUMENT_PREFIX,
                AUTO_PREFIX,
                HELD_PREFIX,
                FOCUS_PREFIX,
                PARCEL_PREFIX,
            )
        )


def spoken_time(at: datetime) -> str:
    """Words Piper reads naturally ("às 15 e 30"), unlike "15:30"."""
    lead, unit = ("à", "hora") if at.hour == 1 else ("às", "horas")
    return f"{lead} {at.hour} {unit}" if at.minute == 0 else f"{lead} {at.hour} e {at.minute}"


def calendar_warnings(events: Iterable[CalendarEvent], lead: timedelta) -> tuple[Reminder, ...]:
    """A spoken warning `lead` before each event, useless (expired) once it starts."""
    return tuple(
        Reminder(
            # the start is part of the id: a moved event must be warned again
            id=f"{CALENDAR_PREFIX}{e.id}-{int(e.start.timestamp())}",
            text=f"{e.title}, {spoken_time(e.start)}",
            at=e.start - lead,
            kind=ReminderKind.REMINDER,
            expires_at=e.start,
        )
        for e in events
    )
