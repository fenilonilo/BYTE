from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import HolidayError
from app.ports.holidays import HolidayPort

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.holidays import Holiday


class InMemoryHolidays(HolidayPort):
    def __init__(self, holidays: Sequence[Holiday] = ()) -> None:
        self._holidays = tuple(holidays)
        self.down = False
        self.calls: list[int] = []

    async def national(self, year: int) -> tuple[Holiday, ...]:
        self.calls.append(year)
        found = tuple(h for h in self._holidays if h.day.year == year)
        if self.down or not found:
            raise HolidayError("no holidays for that year")
        return found
