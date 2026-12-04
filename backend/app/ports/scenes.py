from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.scenes import Scene


class ScenesPort(ABC):
    """Named presets of device actions, kept where the owner can edit them."""

    @abstractmethod
    async def all(self) -> tuple[Scene, ...]:
        """Every scene, in the order they were saved."""

    @abstractmethod
    async def put(self, scene: Scene) -> None:
        """Insert, or replace the scene with the same name. Invalid scene -> SceneError."""

    @abstractmethod
    async def remove(self, name: str) -> None:
        """Raises SceneError for an unknown name."""
