"""What the owner repeats at about the same time."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from statistics import median
from typing import TYPE_CHECKING

from app.domain.notices import day_key

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

WINDOW = timedelta(days=7)
MIN_DAYS = 4
SPREAD = 20  # minutes around the same time
ROUND = 5
DAY = 24 * 60

Key = tuple[str, str, bool]  # action, device ("" for music or the only one), on


@dataclass(frozen=True, slots=True)
class Entry:
    action: str
    device: str
    on: bool
    at: datetime


@dataclass(frozen=True, slots=True)
class Habit:
    action: str
    device: str
    on: bool
    at: time
    days: int


def reduce_call(tool: str, args: Mapping[str, object]) -> Key | None:
    """What a tool call did, without anything else from its arguments; None if not a habit."""
    if tool in ("set_light", "set_climate"):
        power, name = args.get("power"), args.get("name")
        if not isinstance(power, bool):
            return None
        return tool, name.strip() if isinstance(name, str) else "", power
    if tool == "play_music":
        return "music", "", True
    if tool == "control_music" and isinstance(paused := args.get("paused"), bool):
        return "music", "", not paused
    return None


def _minute(at: time) -> int:
    return at.hour * 60 + at.minute


def _offset(minute: int, origin: int) -> int:
    """Signed distance on the clock circle: 00:10 is 20 minutes after 23:50."""
    return (minute - origin + DAY // 2) % DAY - DAY // 2


def apart(a: time, b: time) -> int:
    return abs(_offset(_minute(a), _minute(b)))


def _best(key: Key, entries: Sequence[Entry]) -> Habit | None:
    """The time most days agree on, if enough do."""
    found: tuple[int, int, int] | None = None  # days, -spread, minute
    for anchor in entries:
        origin = _minute(anchor.at.time())
        nearest: dict[object, int] = {}  # one time per day, or a repeated switch outweighs
        for entry in entries:
            off = _offset(_minute(entry.at.time()), origin)
            day = day_key(entry.at)
            if abs(off) <= SPREAD and abs(off) < abs(nearest.get(day, DAY)):
                nearest[day] = off
        offsets = list(nearest.values())
        minute = round((origin + median(offsets)) / ROUND) * ROUND % DAY
        candidate = (len(offsets), min(offsets) - max(offsets), minute)
        if found is None or candidate[:2] > found[:2]:
            found = candidate
    if found is None or found[0] < MIN_DAYS:
        return None
    return Habit(*key, time(*divmod(found[2], 60)), found[0])


def find_habits(entries: Sequence[Entry], now: datetime) -> tuple[Habit, ...]:
    """Every habit of the last 7 days, the one with most days first."""
    recent: dict[Key, list[Entry]] = {}
    for e in entries:
        if timedelta(0) <= now - e.at < WINDOW:
            local = Entry(e.action, e.device, e.on, e.at.astimezone(now.tzinfo))
            recent.setdefault((e.action, e.device, e.on), []).append(local)
    found: list[Habit] = []
    for key, noted in recent.items():
        rest = noted
        while (habit := _best(key, rest)) is not None:
            found.append(habit)
            rest = [e for e in rest if apart(e.at.time(), habit.at) > 2 * SPREAD]
    return tuple(sorted(found, key=lambda h: -h.days))


def find_habit(entries: Sequence[Entry], now: datetime) -> Habit | None:
    return next(iter(find_habits(entries, now)), None)
