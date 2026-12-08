from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.muse import MuseTask


class MuseQueuePort(ABC):
    """Task queue shared with the Muse bridge; Byte submits, the bridge works."""

    @abstractmethod
    async def submit(self, instruction: str) -> MuseTask:
        """Queue a task as pending and return it."""

    @abstractmethod
    async def get(self, task_id: str) -> MuseTask | None:
        """Find a task, live or archived."""

    @abstractmethod
    async def recent(self, limit: int) -> tuple[MuseTask, ...]:
        """Newest first, live and archived."""

    @abstractmethod
    async def unannounced_finished(self) -> tuple[MuseTask, ...]:
        """Finished live tasks, after expiring pending ones older than 24 h."""

    @abstractmethod
    async def archive(self, task_id: str) -> None:
        """Mark a task announced: copy it to history and drop it from the queue."""
