from __future__ import annotations

import contextlib
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from app.domain.camera import LiveView
from app.domain.exceptions import UnknownCameraError

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from app.domain.camera import Quality, ViewQuality
    from app.ports.camera import CameraPort
    from app.ports.live_video import LiveVideoPort


class LiveListener(ABC):
    """The panel's push socket (a WebSocket in production)."""

    @abstractmethod
    async def live_changed(self) -> None:
        """The open live view changed (opened, replaced or closed). Must not raise."""


class CameraLive:
    """The one live camera view the owner asked for, and the WebRTC relay to watch it.

    Seven public methods: the listener pair is the hub pattern, `names` a pass-through."""

    def __init__(
        self, camera: CameraPort, video: LiveVideoPort, clock: Callable[[], datetime]
    ) -> None:
        self._camera = camera
        self._video = video
        self._clock = clock
        self._view: LiveView | None = None
        self._listeners: list[LiveListener] = []

    def attach(self, listener: LiveListener) -> None:
        self._listeners.append(listener)

    def detach(self, listener: LiveListener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def names(self) -> tuple[str, ...]:
        return self._camera.names()

    def current(self) -> LiveView | None:
        return self._view

    async def open(self, name: str, quality: ViewQuality = "auto") -> LiveView:
        self._index(name)
        self._view = LiveView(camera=name, quality=quality, opened_at=self._clock())
        await self._notify()
        return self._view

    async def close(self) -> None:
        if self._view is None:
            return
        self._view = None
        await self._notify()

    async def answer(self, name: str, quality: Quality, offer: str) -> str:
        key = f"cam{self._index(name)}_{quality}"
        source = await self._camera.stream_uri(name, quality)
        return await self._video.answer(key, source, offer)

    def _index(self, name: str) -> int:
        names = self._camera.names()
        if name not in names:
            raise UnknownCameraError(name)
        return names.index(name)

    async def _notify(self) -> None:
        for listener in tuple(self._listeners):
            with contextlib.suppress(Exception):
                await listener.live_changed()
