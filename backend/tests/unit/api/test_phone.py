from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.firebase.firebase_push import FirebasePush, ServiceAccount
from app.api import deps
from app.api.phone import router
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}


def client(firebase: FirebasePush | None) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_firebase] = lambda: firebase
    return TestClient(app)


def firebase(tmp_path: Path) -> FirebasePush:
    return FirebasePush(ServiceAccount("p", "e", "k", "https://t"), tmp_path / "phones.json")


def test_the_phone_registers(tmp_path: Path) -> None:
    res = client(firebase(tmp_path)).post(
        "/api/v1/phone/token", json={"token": "fcm:tok_1-a"}, headers=AUTH
    )
    assert res.status_code == 200
    assert json.loads((tmp_path / "phones.json").read_text()) == ["fcm:tok_1-a"]


async def test_the_phone_fetches_a_notice(tmp_path: Path) -> None:
    push = firebase(tmp_path)  # no phone registered: send keeps the notice, no network
    web = client(push)
    await push.send("Documento pronto", "Relatório", "default", "document:abc")
    notice_id = next(iter(push._notices))  # pyright: ignore[reportPrivateUsage]
    res = web.get(f"/api/v1/phone/notices/{notice_id}", headers=AUTH)
    assert res.json() == {
        "id": notice_id,
        "title": "Documento pronto",
        "body": "Relatório",
        "priority": "default",
        "link": "document:abc",
    }
    assert web.get("/api/v1/phone/notices/unknown", headers=AUTH).status_code == 404


def test_bad_tokens_and_ids_are_refused(tmp_path: Path) -> None:
    web = client(firebase(tmp_path))
    for token in ("", "a b", "x" * 4097, "<script>"):
        res = web.post("/api/v1/phone/token", json={"token": token}, headers=AUTH)
        assert res.status_code == 422
    res = web.post("/api/v1/phone/token", json={"token": "a", "extra": 1}, headers=AUTH)
    assert res.status_code == 422
    assert web.get("/api/v1/phone/notices/a.b", headers=AUTH).status_code == 422


def test_firebase_off_is_503_and_no_token_is_401(tmp_path: Path) -> None:
    web = client(None)
    assert web.post("/api/v1/phone/token", json={"token": "a"}, headers=AUTH).status_code == 503
    assert web.get("/api/v1/phone/notices/abc", headers=AUTH).status_code == 503
    on = client(firebase(tmp_path))
    assert on.post("/api/v1/phone/token", json={"token": "a"}).status_code == 401
    assert on.get("/api/v1/phone/notices/abc").status_code == 401
