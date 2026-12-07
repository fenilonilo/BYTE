from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import wall

if TYPE_CHECKING:
    from app.ports.camera import CameraPort

JPEG = b"\xff\xd8\xff\xe0fake"


def _fake() -> CameraPort:
    return FakeCameraPort({"garagem": JPEG, "quintal": JPEG}, down={"quintal"}, clock=wall)


# Task 3 appends its real adapter factory here; the suite below stays unchanged.
@pytest.fixture(params=[_fake], ids=["fake"])
def camera(request: pytest.FixtureRequest) -> CameraPort:
    factory: CameraPort = request.param()
    return factory


async def test_snapshot_returns_jpeg_for_known_camera(camera: CameraPort) -> None:
    f = await camera.snapshot("garagem")
    assert f.camera == "garagem" and f.jpeg.startswith(b"\xff\xd8")


async def test_unknown_camera_raises(camera: CameraPort) -> None:
    with pytest.raises(UnknownCameraError):
        await camera.snapshot("inexistente")


async def test_unavailable_camera_raises(camera: CameraPort) -> None:
    with pytest.raises(CameraUnavailableError):
        await camera.snapshot("quintal")


def test_names_lists_configured(camera: CameraPort) -> None:
    assert "garagem" in camera.names()
