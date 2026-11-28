from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date

    from app.domain.routine import RoutineTask


class RoutineSourcePort(ABC):
    """Where the owner plans the week (Notion). Read-only."""

    @abstractmethod
    async def notes(self) -> str:
        """The routine page as plain Markdown. Raises RoutineSourceError when unreachable."""

    @abstractmethod
    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        """Tasks dated from `start` up to, not including, `end`. Raises RoutineSourceError."""

    @abstractmethod
    async def aclose(self) -> None:
        """Release the connection pool at shutdown."""
