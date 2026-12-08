from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date

    from app.domain.routine import RoutineTask


class RoutineWriterPort(ABC):
    """Edits the owner's week in Notion. Every change is reversible there."""

    @abstractmethod
    async def set_status(self, task_id: str, status: str) -> None:
        """Mark a task Planejada, Feita, Mínima or Furou. Raises RoutineSourceError."""

    @abstractmethod
    async def update(
        self,
        task_id: str,
        *,
        day: date | None = None,
        start: str | None = None,
        minutes: int | None = None,
        title: str | None = None,
        minimum: str | None = None,
        notes: str | None = None,
    ) -> None:
        """Change only the fields given. Raises RoutineSourceError."""

    @abstractmethod
    async def create(
        self,
        day: date,
        *,
        start: str,
        minutes: int | None,
        title: str,
        kind: str,
        minimum: str,
        notes: str,
    ) -> RoutineTask:
        """Add a Planejada task. Raises RoutineSourceError."""
