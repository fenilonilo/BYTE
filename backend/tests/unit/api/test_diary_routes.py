from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.files.json_diary import JsonDiary
from app.adapters.memory.in_memory_diary import InMemoryDiary
from app.adapters.memory.in_memory_lists import InMemoryLists
from app.api import deps
from app.api.control import router
from app.api.errors import install_error_handlers
from tests.contracts.diary_contract import entry
from tests.fakes.clock import WALL, wall
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from pathlib import Path

    from app.ports.diary import DiaryPort

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}
P = "/api/v1/diary"


def client(diary: DiaryPort) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_diary] = lambda: diary
    app.dependency_overrides[deps.get_wall_clock] = lambda: wall
    return TestClient(app)


async def test_get_is_newest_first_within_the_days_asked() -> None:
    diary = InMemoryDiary()
    await diary.add(entry("old", WALL - timedelta(days=31)))
    await diary.add(entry("a", WALL - timedelta(days=2), "antes"))
    await diary.add(entry("b", WALL, "agora"))
    body = client(diary).get(P, headers=AUTH).json()
    assert body["entries"][0] == {
        "id": "b",
        "at": "2026-10-21T12:00:00Z",
        "text": "agora",
        "summary": "dia cheio",
    }
    assert [e["id"] for e in body["entries"]] == ["b", "a"]
    assert len(client(diary).get(f"{P}?days=366", headers=AUTH).json()["entries"]) == 3


async def test_get_is_bounded() -> None:
    diary = InMemoryDiary()
    for i in range(201):
        await diary.add(entry(f"e{i}", WALL - timedelta(minutes=i)))
    api = client(diary)
    entries = api.get(P, headers=AUTH).json()["entries"]
    assert (len(entries), entries[0]["id"]) == (200, "e0")
    for bad in (0, 367):
        assert api.get(f"{P}?days={bad}", headers=AUTH).status_code == 422


async def test_delete() -> None:
    diary = InMemoryDiary()
    await diary.add(entry("a", WALL))
    api = client(diary)
    assert api.delete(f"{P}/a", headers=AUTH).status_code == 204
    assert api.delete(f"{P}/a", headers=AUTH).status_code == 404


async def test_both_need_the_token() -> None:
    api = client(InMemoryDiary())
    assert api.get(P).status_code == 401
    assert api.delete(f"{P}/a").status_code == 401


def test_an_unreadable_file_is_a_generic_500(tmp_path: Path) -> None:
    (tmp_path / "2026-10.json").write_text("{segredo", encoding="utf-8")
    response = client(JsonDiary(tmp_path)).get(P, headers=AUTH)
    assert response.status_code == 500
    assert "segredo" not in response.text


async def test_the_app_asks_about_tasks_only_with_real_lists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    monkeypatch.setenv("BYTE_DIARY_DIR", str(tmp_path / "diary"))
    assert isinstance(deps.get_lists(), InMemoryLists)
    tool = deps.get_tools().get("write_diary")
    reply = await tool.execute({"text": "x", "summary": "x", "tasks": ["ligar"]}, "k")
    assert reply == "Guardei no diário."
    assert len(list((tmp_path / "diary").glob("*.json"))) == 1
