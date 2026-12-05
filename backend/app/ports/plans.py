from __future__ import annotations

from abc import ABC, abstractmethod


class PlansPort(ABC):
    """The owner's day-by-day plans (Markdown), one file per front: `go`, `corrida`."""

    @abstractmethod
    async def read(self, front: str) -> str:
        """The whole file. Raises PlanError if it is missing or unreadable."""

    @abstractmethod
    async def write(self, front: str, text: str) -> None:
        """Replace the file, keeping a timestamped `.bak` of the old text. Raises PlanError."""
