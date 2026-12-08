from __future__ import annotations

import contextlib
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.camera import CameraFrame
    from app.ports.camera import CameraPort


class CameraListener(ABC):
    """The panel's push socket (a WebSocket in production)."""

    @abstractmethod
    async def changed(self, name: str) -> None:
        """A camera has a new latest frame. Must not raise."""


class CameraHub:
    """Takes snapshots and keeps the latest frame of each camera for the panel; moves cameras.

    Six public methods: the listener pair is the hub pattern, `move` a PTZ pass-through."""

    def __init__(self, camera: CameraPort) -> None:
        self._camera = camera
        self._latest: dict[str, CameraFrame] = {}
        self._listeners: list[CameraListener] = []

    def attach(self, listener: CameraListener) -> None:
        self._listeners.append(listener)

    def detach(self, listener: CameraListener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def names(self) -> tuple[str, ...]:
        return self._camera.names()

    def latest(self, name: str) -> CameraFrame | None:
        return self._latest.get(name)

    async def move(self, name: str, pan: float, tilt: float, zoom: float) -> None:
        await self._camera.move(name, pan, tilt, zoom)

    async def snapshot(self, name: str) -> CameraFrame:
        frame = await self._camera.snapshot(name)
        self._latest[name] = frame
        for listener in tuple(self._listeners):
            with contextlib.suppress(Exception):
                await listener.changed(name)
        return frame
