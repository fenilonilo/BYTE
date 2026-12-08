from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.camera import CameraFrame, Quality


class CameraPort(ABC):
    """Still frames, PTZ and stream addresses of the home's cameras, by configured name."""

    @abstractmethod
    async def snapshot(self, name: str) -> CameraFrame:
        """One JPEG frame. Raises UnknownCameraError and CameraUnavailableError."""

    @abstractmethod
    def names(self) -> tuple[str, ...]:
        """Configured camera names."""

    @abstractmethod
    async def move(self, name: str, pan: float, tilt: float, zoom: float) -> None:
        """Continuous move at these velocities (-1..1); all zero stops the camera."""

    @abstractmethod
    async def stream_uri(self, name: str, quality: Quality) -> str:
        """RTSP address with credentials, for the video relay only. Never log it."""
