from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.camera import CameraFrame
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from app.ports.camera import CameraPort

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime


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

    async def snapshot(self, name: str) -> CameraFrame:
        if name in self._down:
            raise CameraUnavailableError(name)
        if name not in self._frames:
            raise UnknownCameraError(name)
        return CameraFrame(camera=name, jpeg=self._frames[name], taken_at=self._clock())

    def names(self) -> tuple[str, ...]:
        return tuple(self._frames)
