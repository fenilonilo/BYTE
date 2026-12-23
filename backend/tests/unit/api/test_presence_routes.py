from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.memory.in_memory_state import InMemoryState
from app.api.control import router
from app.api.deps import get_notice_desk, get_presence, get_settings
from app.application.presence import Presence
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings

pytestmark = pytest.mark.unit

URL = "/api/v1/presence"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOON = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def app_with() -> tuple[FastAPI, Presence]:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    presence = Presence(InMemoryState(), lambda: NOON, RecordingLogger())
    app.dependency_overrides[get_settings] = make_settings
    app.dependency_overrides[get_presence] = lambda: presence
    return app, presence


def test_the_phone_says_home_or_away() -> None:
    app, _ = app_with()
    http = TestClient(app)
    assert http.get(URL, headers=AUTH).json() == {"state": "unknown", "since": None}
    assert http.post(URL, json={"state": "away"}, headers=AUTH).status_code == 204
    body = http.get(URL, headers=AUTH).json()
    assert body["state"] == "away"
    assert datetime.fromisoformat(body["since"]) == NOON


@pytest.mark.parametrize("body", [{"state": "away", "latitude": 1.0}, {"state": "unknown"}, {}])
def test_nothing_but_the_state_is_accepted(body: dict[str, object]) -> None:
    app, _ = app_with()
    http = TestClient(app)
    assert http.post(URL, json=body, headers=AUTH).status_code == 422
    assert http.get(URL, headers=AUTH).json()["state"] == "unknown"


def test_presence_needs_the_token() -> None:
    app, _ = app_with()
    http = TestClient(app)
    assert http.get(URL).status_code == 401
    assert http.post(URL, json={"state": "away"}).status_code == 401


def test_callbacks_run_once_per_change_and_never_fail_the_request() -> None:
    app, presence = app_with()
    got: list[bool] = []

    async def works(arrived: bool) -> None:
        await asyncio.sleep(0.01)  # still running when the request is over
        got.append(arrived)

    async def fails(arrived: bool) -> None:
        raise RuntimeError

    presence.on_change(fails)
    presence.on_change(works)
    with TestClient(app) as http:  # one event loop for every request
        for state in ("home", "away", "away", "home"):
            assert http.post(URL, json={"state": state}, headers=AUTH).status_code == 204
        http.portal.call(asyncio.sleep, 0.05)  # pyright: ignore[reportOptionalMemberAccess]
    assert got == [False, True]


def test_the_desk_asks_presence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    assert get_notice_desk()._away == get_presence().away  # pyright: ignore[reportPrivateUsage]
