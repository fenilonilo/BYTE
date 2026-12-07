from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.camera import CameraFrame


class CameraPort(ABC):
    """Still frames from the home's cameras, addressed by configured name."""

    @abstractmethod
    async def snapshot(self, name: str) -> CameraFrame:
        """One JPEG frame. Raises UnknownCameraError and CameraUnavailableError."""

    @abstractmethod
    def names(self) -> tuple[str, ...]:
        """Configured camera names."""
