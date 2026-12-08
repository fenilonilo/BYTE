from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.camera import CameraFrame
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from app.ports.camera import CameraPort

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.domain.camera import Quality


class FakeCameraPort(CameraPort):
    def __init__(
        self,
        frames: Mapping[str, bytes],
        *,
        down: set[str] | None = None,
        clock: Callable[[], datetime],
    ) -> None:
        self._frames = dict(frames)
        self._down = set(down or ())
        self._clock = clock
        self.moves: list[tuple[str, float, float, float]] = []

    def _check(self, name: str) -> None:
        if name in self._down:
            raise CameraUnavailableError(name)
        if name not in self._frames:
            raise UnknownCameraError(name)

    async def snapshot(self, name: str) -> CameraFrame:
        self._check(name)
        return CameraFrame(camera=name, jpeg=self._frames[name], taken_at=self._clock())

    def names(self) -> tuple[str, ...]:
        return tuple(self._frames)

    async def move(self, name: str, pan: float, tilt: float, zoom: float) -> None:
        self._check(name)
        self.moves.append((name, pan, tilt, zoom))

    async def stream_uri(self, name: str, quality: Quality) -> str:
        self._check(name)
        return f"rtsp://fake/{name}/{quality}"
