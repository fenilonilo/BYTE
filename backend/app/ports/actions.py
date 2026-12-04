from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.actions import ScheduledAction


class ActionStorePort(ABC):
    """Device actions waiting for their time."""

    @abstractmethod
    async def all(self) -> tuple[ScheduledAction, ...]:
        """Every action, soonest first."""

    @abstractmethod
    async def put(self, action: ScheduledAction) -> None:
        """Insert, or replace the action with the same id."""

    @abstractmethod
    async def remove(self, action_id: str) -> None:
        """Raises ActionNotFoundError for an unknown id."""
