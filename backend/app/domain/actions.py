from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# Never a tool that asks for confirmation: nobody is there to say yes when it fires.
ACTION_TOOLS = frozenset(
    {"set_light", "set_climate", "control_music", "play_music", "run_scene", "say"}
)
SATURDAY = 5
STALE_AFTER = timedelta(minutes=10)  # server was off: skip, never fire late


class Repeat(StrEnum):
    NONE = "none"
    DAILY = "daily"
    WEEKDAYS = "weekdays"
    WEEKENDS = "weekends"


REPEAT_WORDS = {
    Repeat.NONE: "",
    Repeat.DAILY: "todo dia",
    Repeat.WEEKDAYS: "dias úteis",
    Repeat.WEEKENDS: "fins de semana",
}


@dataclass(frozen=True, slots=True)
class ScheduledAction:
    id: str
    tool: str
    args: Mapping[str, object]
    at: datetime
    label: str
    repeat: Repeat = Repeat.NONE

    def is_due(self, now: datetime) -> bool:
        return self.at <= now

    def is_stale(self, now: datetime) -> bool:
        return now - self.at > STALE_AFTER


def _allows(repeat: Repeat, weekday: int) -> bool:
    if repeat is Repeat.WEEKDAYS:
        return weekday < SATURDAY
    if repeat is Repeat.WEEKENDS:
        return weekday >= SATURDAY
    return True


def next_occurrence(at: datetime, repeat: Repeat, now: datetime) -> datetime | None:
    """The first valid day-and-clock time after both `at` and `now`, in `now`'s zone.

    The wall-clock time is kept across DST changes. None for a one-shot action."""
    if repeat is Repeat.NONE:
        return None
    zone = now.tzinfo
    local = at.astimezone(zone)
    clock: time = local.time()
    day = max(local.date(), now.date())
    while True:
        candidate = datetime.combine(day, clock, tzinfo=zone)
        if candidate > now and candidate > at and _allows(repeat, day.weekday()):
            return candidate
        day += timedelta(days=1)
