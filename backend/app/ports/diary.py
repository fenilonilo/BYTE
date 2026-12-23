from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from app.domain.diary import DiaryEntry


class DiaryPort(ABC):
    """What the owner thought out loud; private, and his to delete."""

    @abstractmethod
    async def add(self, entry: DiaryEntry) -> None:
        """An id already stored is left as it is. Cannot keep it -> DiaryError."""

    @abstractmethod
    async def list(self, since: datetime) -> tuple[DiaryEntry, ...]:
        """Entries at or after `since`, newest first. Unreadable -> DiaryError."""

    @abstractmethod
    async def remove(self, entry_id: str) -> None:
        """Unknown id -> DiaryNotFoundError."""
