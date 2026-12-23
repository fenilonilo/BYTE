from __future__ import annotations

from dataclasses import dataclass
from datetime import date

LEAP_DAY = (2, 29)


@dataclass(frozen=True, slots=True)
class Holiday:
    day: date
    name: str


def in_year(day: date, year: int) -> date:
    """Where a yearly holiday falls in `year`; 29 February becomes the 28th when there is none."""
    try:
        return day.replace(year=year)
    except ValueError:
        if (day.month, day.day) != LEAP_DAY:
            raise
        return date(year, 2, 28)
