from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.memory import MemoryFact


class MemoryStorePort(ABC):
    """Durable facts about the owner, kept across conversations and restarts."""

    @abstractmethod
    async def all(self) -> tuple[MemoryFact, ...]:
        """Every fact, oldest first."""

    @abstractmethod
    async def put(self, fact: MemoryFact) -> None:
        """Insert, or replace the fact with the same id."""

    @abstractmethod
    async def remove(self, fact_id: str) -> None:
        """Raises MemoryNotFoundError for an unknown id."""
