from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from app.adapters.onvif.onvif_camera import CameraSettings, OnvifCamera
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import wall
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from app.ports.camera import CameraPort

JPEG = b"\xff\xd8\xff\xe0fake"


def _fake() -> CameraPort:
    return FakeCameraPort({"garagem": JPEG, "quintal": JPEG}, down={"quintal"}, clock=wall)


def _onvif() -> CameraPort:
    raw = os.environ.get("BYTE_CAMERAS_CONTRACT", "")  # name:host:port:user:password
    if not raw:
        pytest.skip("BYTE_CAMERAS_CONTRACT not set: no reachable camera")
    name, host, port, user, password = raw.split(":", 4)
    return OnvifCamera(
        [CameraSettings(name, host, int(port), user, password)], wall, RecordingLogger()
    )


# The real adapter needs a camera named "garagem" and cannot simulate "quintal" down.
@pytest.fixture(
    params=[_fake, pytest.param(_onvif, marks=pytest.mark.integration)], ids=["fake", "onvif"]
)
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


async def test_move_unknown_raises(camera: CameraPort) -> None:
    with pytest.raises(UnknownCameraError):
        await camera.move("inexistente", 0.5, 0.0, 0.0)


async def test_stream_uri_unknown_raises(camera: CameraPort) -> None:
    with pytest.raises(UnknownCameraError):
        await camera.stream_uri("inexistente", "hd")


async def test_stream_uri_known_is_rtsp(camera: CameraPort) -> None:
    assert (await camera.stream_uri("garagem", "hd")).startswith("rtsp://")


async def test_move_unavailable_raises(camera: CameraPort) -> None:
    with pytest.raises(CameraUnavailableError):
        await camera.move("quintal", 0.0, 0.0, 0.0)
