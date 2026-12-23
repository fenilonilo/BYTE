from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.ports.holidays import HolidayPort


class HolidayPortContract(ABC):
    """Every HolidayPort adapter must pass this. `make()` must know Christmas 2026."""

    @abstractmethod
    def make(self) -> HolidayPort: ...

    async def test_a_year_brings_its_own_national_holidays(self) -> None:
        found = await self.make().national(2026)
        assert date(2026, 12, 25) in {h.day for h in found}
        assert all(h.day.year == 2026 and h.name for h in found)
