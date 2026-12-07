from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.cameras import router
from app.application.camera_hub import CameraHub
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import wall
from tests.fakes.world import TOKEN, make_settings

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}
JPEG = b"\xff\xd8\xff"


def make(hub: CameraHub | None) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_camera_hub] = lambda: hub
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
