from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.holidays import Holiday


class HolidayPort(ABC):
    """The national holidays of the owner's country."""

    @abstractmethod
    async def national(self, year: int) -> tuple[Holiday, ...]:
        """Every national holiday of `year`, never empty; `HolidayError` when unavailable."""
