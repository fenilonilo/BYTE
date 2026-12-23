"""Whether something Byte says on its own is spoken now, held, or sent to the phone."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from app.domain.briefing import cap
from app.domain.exceptions import ConfigError
from app.domain.reminders import (
    ACTION_PREFIX,
    AUTO_PREFIX,
    BLOCK_PREFIX,
    BRIEFING_PREFIX,
    DOCUMENT_PREFIX,
    HELD_PREFIX,
    MUSE_PREFIX,
    NUDGE_PREFIX,
    PARCEL_KIND,
    PARCEL_PREFIX,
    WEEK_PREFIX,
    Reminder,
    ReminderKind,
)

MAX_SPONTANEOUS = 3
DAY_TURNS = time(5)
_WINDOW = re.compile(r"(\d\d:\d\d)-(\d\d:\d\d)")
_SCHEDULED = (
    BRIEFING_PREFIX,
    NUDGE_PREFIX,
    BLOCK_PREFIX,
    WEEK_PREFIX,
    ACTION_PREFIX,
    MUSE_PREFIX,
    DOCUMENT_PREFIX,
    HELD_PREFIX,
    PARCEL_PREFIX,
)


class NoticeClass(StrEnum):
    OWNER = "owner"
    SCHEDULED = "scheduled"
    SPONTANEOUS = "spontaneous"


class Route(StrEnum):
    DELIVER = "deliver"
    HOLD = "hold"
    PHONE = "phone"


@dataclass(frozen=True, slots=True)
class NoticeContext:
    quiet: bool
    talking: bool
    away: bool
    spontaneous_today: int
    focused: bool = False


@dataclass(frozen=True, slots=True)
class Missed:
    text: str
    at: datetime
    kind: str = ""  # what "menos disso" silences; "" when Byte did not raise it by itself


def notice_class(reminder: Reminder) -> NoticeClass:
    """From the id; anything without a known prefix is the owner's."""
    if reminder.kind is ReminderKind.ALARM:
        return NoticeClass.OWNER
    if reminder.id.startswith(AUTO_PREFIX):
        return NoticeClass.SPONTANEOUS
    if reminder.id.startswith(_SCHEDULED):
        return NoticeClass.SCHEDULED
    return NoticeClass.OWNER


def route(reminder: Reminder, ctx: NoticeContext) -> Route:
    cls = notice_class(reminder)
    if cls is NoticeClass.OWNER:
        return Route.DELIVER
    over = cls is NoticeClass.SPONTANEOUS and ctx.spontaneous_today >= MAX_SPONTANEOUS
    if ctx.quiet or ctx.talking or ctx.focused or over:
        return Route.HOLD
    if ctx.away:
        return Route.PHONE if reminder.phone_fallback else Route.HOLD
    return Route.DELIVER


def parse_window(value: str) -> tuple[time, time] | None:
    """`HH:MM-HH:MM`, or None when empty."""
    if not value.strip():
        return None
    match = _WINDOW.fullmatch(value.strip())
    try:
        if match is None:
            raise ValueError(value)
        start, end = time.fromisoformat(match[1]), time.fromisoformat(match[2])
    except ValueError as exc:
        raise ConfigError("expected HH:MM-HH:MM") from exc
    if start == end:
        raise ConfigError("expected HH:MM-HH:MM with different times")
    return start, end


def quiet_now(window: tuple[time, time] | None, now: datetime) -> bool:
    if window is None:
        return False
    start, end = window
    at = now.time()
    return start <= at < end if start < end else at >= start or at < end


def day_end(now: datetime) -> datetime:
    """The next 05:00: an evening that runs past midnight is still the same day."""
    end = datetime.combine(now.date(), DAY_TURNS, now.tzinfo)
    return end if now < end else end + timedelta(days=1)


def day_key(now: datetime) -> date:
    return day_end(now).date() - timedelta(days=1)


def kind_of(reminder_id: str) -> str:
    """What "menos disso" silences: `auto-<kind>-<rest>` or a parcel's; "" for anything else."""
    if reminder_id.startswith(PARCEL_PREFIX):
        return PARCEL_KIND
    if not reminder_id.startswith(AUTO_PREFIX):
        return ""
    return reminder_id.removeprefix(AUTO_PREFIX).split("-", 1)[0]


def merged(batch: tuple[Reminder, ...], now: datetime, opening: str) -> Reminder:
    """Several held notices as the one thing Byte says about them."""
    body = ". ".join(r.text.rstrip(" .") for r in batch)
    ends = [r.expires_at for r in batch if r.expires_at is not None]
    return Reminder(
        f"{HELD_PREFIX}{int(now.timestamp())}",
        cap(f"{opening}: {body}."),
        now,
        ReminderKind.REMINDER,
        max(ends) if len(ends) == len(batch) else None,
        phone_fallback=any(r.phone_fallback for r in batch),
    )
