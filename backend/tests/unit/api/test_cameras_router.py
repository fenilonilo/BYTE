from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.cameras import router
from app.application.camera_hub import CameraHub
from app.application.camera_live import CameraLive
from app.application.pending_actions import PendingActionStore
from app.application.registry import Registry
from app.application.tool_runner import ToolRunner
from app.application.tools.cameras import CameraSnapshot, CloseCameraLive
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import FakeClock, wall
from tests.fakes.live_video import FakeLiveVideo
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from app.application.tool import Tool

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}
JPEG = b"\xff\xd8\xff"


def make(hub: CameraHub | None, live: CameraLive | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_camera_hub] = lambda: hub
    app.dependency_overrides[deps.get_camera_live] = lambda: live
    registry: Registry[Tool] = Registry()
    if hub is not None:
        registry.register("camera_snapshot", CameraSnapshot(hub))
    if live is not None:
        registry.register("close_camera_live", CloseCameraLive(live))
    runner = ToolRunner(registry, PendingActionStore(FakeClock()), RecordingLogger())
    app.dependency_overrides[deps.get_runner] = lambda: runner
    return TestClient(app)


def new_hub() -> CameraHub:
    return CameraHub(FakeCameraPort({"garagem": JPEG}, clock=wall))


def test_list_cameras() -> None:
    res = make(new_hub()).get("/api/v1/cameras", headers=AUTH)
    assert res.status_code == 200
    assert "garagem" in res.json()["cameras"]


def test_list_empty_without_hub() -> None:
    assert make(None).get("/api/v1/cameras", headers=AUTH).json() == {"cameras": []}


def test_latest_404_before_capture() -> None:
    res = make(new_hub()).get("/api/v1/cameras/garagem/latest.jpg", headers=AUTH)
    assert res.status_code == 404


async def test_latest_serves_jpeg_after_capture() -> None:
    hub = new_hub()
    await hub.snapshot("garagem")
    res = make(hub).get("/api/v1/cameras/garagem/latest.jpg", headers=AUTH)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("image/jpeg")
    assert res.content == JPEG


def test_latest_unknown_or_pathlike_name_404() -> None:
    c = make(new_hub())
    assert c.get("/api/v1/cameras/..%2f..%2fetc/latest.jpg", headers=AUTH).status_code == 404
    assert c.get("/api/v1/cameras/nope/latest.jpg", headers=AUTH).status_code == 404
    assert make(None).get("/api/v1/cameras/x/latest.jpg", headers=AUTH).status_code == 404


def test_requires_auth() -> None:
    assert make(new_hub()).get("/api/v1/cameras").status_code == 401


ACCENTED = "/api/v1/cameras/%C3%81rea%20do%20Fundo"


def live_world(
    *, video_down: bool = False
) -> tuple[FakeCameraPort, CameraHub, CameraLive, TestClient]:
    port = FakeCameraPort(
        {"Área do Fundo": JPEG, "Portão": JPEG, "quintal": JPEG}, down={"quintal"}, clock=wall
    )
    hub = CameraHub(port)
    live = CameraLive(port, FakeLiveVideo(down=video_down), wall)
    return port, hub, live, make(hub, live)


async def test_live_state_roundtrip() -> None:
    _, _, live, c = live_world()
    assert c.get("/api/v1/cameras/live", headers=AUTH).json() == {"live": None}
    await live.open("Portão", "sd")
    got = c.get("/api/v1/cameras/live", headers=AUTH).json()
    assert got == {"live": {"camera": "Portão", "quality": "sd"}}
    assert c.delete("/api/v1/cameras/live", headers=AUTH).status_code == 204
    assert c.get("/api/v1/cameras/live", headers=AUTH).json() == {"live": None}


def test_live_state_without_feature_is_null() -> None:
    assert make(new_hub()).get("/api/v1/cameras/live", headers=AUTH).json() == {"live": None}


def test_close_without_feature_is_204() -> None:
    assert make(new_hub()).delete("/api/v1/cameras/live", headers=AUTH).status_code == 204


def test_webrtc_returns_answer_for_accented_name() -> None:
    _, _, _, c = live_world()
    res = c.post(f"{ACCENTED}/webrtc", json={"sdp": "v=0 offer", "quality": "sd"}, headers=AUTH)
    assert res.status_code == 200 and res.json() == {"sdp": "v=0 answer"}


def test_webrtc_video_down_503() -> None:
    _, _, _, c = live_world(video_down=True)
    res = c.post(f"{ACCENTED}/webrtc", json={"sdp": "v=0 offer"}, headers=AUTH)
    assert res.status_code == 503 and "rtsp" not in res.text


def test_webrtc_camera_down_503() -> None:
    _, _, _, c = live_world()
    res = c.post("/api/v1/cameras/quintal/webrtc", json={"sdp": "v=0 offer"}, headers=AUTH)
    assert res.status_code == 503


def test_webrtc_unknown_404() -> None:
    _, _, _, c = live_world()
    res = c.post("/api/v1/cameras/nope/webrtc", json={"sdp": "v=0 offer"}, headers=AUTH)
    assert res.status_code == 404


def test_webrtc_off_404() -> None:
    res = make(new_hub()).post(
        "/api/v1/cameras/garagem/webrtc", json={"sdp": "v=0 offer"}, headers=AUTH
    )
    assert res.status_code == 404


def test_webrtc_bad_body_422() -> None:
    _, _, _, c = live_world()
    assert c.post(f"{ACCENTED}/webrtc", json={"sdp": ""}, headers=AUTH).status_code == 422
    res = c.post(f"{ACCENTED}/webrtc", json={"sdp": "v=0", "quality": "4k"}, headers=AUTH)
    assert res.status_code == 422


def test_move_and_stop() -> None:
    port, _, _, c = live_world()
    res = c.post(f"{ACCENTED}/move", json={"pan": -0.5, "zoom": 0.25}, headers=AUTH)
    assert res.status_code == 204
    assert c.post(f"{ACCENTED}/stop", headers=AUTH).status_code == 204
    assert port.moves == [("Área do Fundo", -0.5, 0.0, 0.25), ("Área do Fundo", 0.0, 0.0, 0.0)]


def test_move_out_of_range_422() -> None:
    port, _, _, c = live_world()
    assert c.post(f"{ACCENTED}/move", json={"pan": 1.5}, headers=AUTH).status_code == 422
    assert port.moves == []


def test_move_camera_down_503_and_unknown_404() -> None:
    _, _, _, c = live_world()
    assert (
        c.post("/api/v1/cameras/quintal/move", json={"pan": 0.5}, headers=AUTH).status_code == 503
    )
    assert c.post("/api/v1/cameras/nope/stop", headers=AUTH).status_code == 404
    assert make(None).post("/api/v1/cameras/x/stop", headers=AUTH).status_code == 404


def test_snapshot_route_runs_tool() -> None:
    _, hub, _, c = live_world()
    res = c.post(f"{ACCENTED}/snapshot", headers=AUTH)
    assert res.status_code == 200
    assert res.json() == {"message": "Snapshot de Área do Fundo no painel."}
    assert hub.latest("Área do Fundo") is not None


def test_new_routes_need_token() -> None:
    _, _, _, c = live_world()
    assert c.get("/api/v1/cameras/live").status_code == 401
    assert c.post(f"{ACCENTED}/stop").status_code == 401
