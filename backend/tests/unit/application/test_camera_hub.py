from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.application.camera_hub import CameraHub, CameraListener
from app.domain.exceptions import CameraUnavailableError
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import wall

if TYPE_CHECKING:
    from collections.abc import Callable


class _Listener(CameraListener):
    def __init__(self, on_change: Callable[[str], object]) -> None:
        self._on_change = on_change

    async def changed(self, name: str) -> None:
        self._on_change(name)


class _Raising(CameraListener):
    async def changed(self, name: str) -> None:
        raise RuntimeError("panel link broke")


async def test_snapshot_stores_latest_and_notifies() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    seen: list[str] = []
    hub.attach(_Listener(seen.append))
    f = await hub.snapshot("garagem")
    assert hub.latest("garagem") is f and seen == ["garagem"]


async def test_latest_is_none_before_capture() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    assert hub.latest("garagem") is None


async def test_broken_listener_does_not_fail_snapshot() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    hub.attach(_Raising())
    f = await hub.snapshot("garagem")
    assert hub.latest("garagem") is f


async def test_unavailable_propagates_and_stores_nothing() -> None:
    hub = CameraHub(FakeCameraPort({"quintal": b""}, down={"quintal"}, clock=wall))
    with pytest.raises(CameraUnavailableError):
        await hub.snapshot("quintal")
    assert hub.latest("quintal") is None


async def test_move_passes_through() -> None:
    port = FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall)
    await CameraHub(port).move("garagem", 0.5, 0.0, -0.5)
    assert port.moves == [("garagem", 0.5, 0.0, -0.5)]
