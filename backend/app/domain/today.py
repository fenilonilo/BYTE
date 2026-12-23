from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TodayItem:
    """One line of the day's timeline in the panel."""

    time: str | None  # "HH:MM"; None when the item has no time of day
    kind: str  # holiday, event, task, reminder, alarm, action, alert, bill or parcel
    title: str
    detail: str | None = None
    status: str | None = None
    id: str | None = None


def sort_items(items: list[TodayItem]) -> list[TodayItem]:
    """Untimed first, then by time; ties keep the order the sources gave."""
    return sorted(items, key=lambda i: (i.time is not None, i.time or ""))
