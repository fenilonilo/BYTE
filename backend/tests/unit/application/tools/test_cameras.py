from __future__ import annotations

from app.application.camera_hub import CameraHub
from app.application.tools.cameras import CameraSnapshot
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import wall


async def test_snapshot_tool_reports_panel_line() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    out = await CameraSnapshot(hub).execute({"camera": "garagem"}, key="garagem")
    assert out == "Snapshot de garagem no painel."
    assert hub.latest("garagem") is not None


async def test_unknown_camera_lists_names() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    out = await CameraSnapshot(hub).execute({"camera": "x"}, key="x")
    assert "garagem" in out


async def test_unavailable_camera_message() -> None:
    hub = CameraHub(FakeCameraPort({"quintal": b""}, down={"quintal"}, clock=wall))
    out = await CameraSnapshot(hub).execute({"camera": "quintal"}, key="quintal")
    assert out == "Câmera quintal indisponível agora."


def test_not_confirmation_gated() -> None:
    assert CameraSnapshot.spec.requires_confirmation is False
