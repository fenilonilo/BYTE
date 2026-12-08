from __future__ import annotations

from datetime import date

import pytest

from app.adapters.notion.notion_routine import parse_task
from app.domain.exceptions import RoutineSourceError
from tests.unit.adapters.test_notion_routine import ROW, FakeResponse, make

pytestmark = pytest.mark.unit


def test_parse_task_keeps_the_page_id() -> None:
    task = parse_task({"id": "pg-1", **ROW})
    assert task is not None
    assert task.id == "pg-1"


async def test_set_status_patches_a_select(monkeypatch: pytest.MonkeyPatch) -> None:
    notion, session = make(monkeypatch, FakeResponse(200))
    await notion.set_status("pg-1", "Feita")
    assert session.calls == [
        (
            "PATCH",
            "https://api.notion.com/v1/pages/pg-1",
            {"properties": {"Status": {"select": {"name": "Feita"}}}},
        )
    ]


async def test_update_sends_only_the_given_fields_with_their_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notion, session = make(monkeypatch, FakeResponse(200))
    await notion.update(
        "pg-1", day=date(2026, 12, 5), start="07:00", minutes=30, title="Corrida", minimum="10 min"
    )
    assert session.calls[0][2]["properties"] == {
        "Task": {"title": [{"text": {"content": "Corrida"}}]},
        "Data": {"date": {"start": "2026-12-05"}},
        "Início": {"rich_text": [{"text": {"content": "07:00"}}]},
        "Duração (min)": {"number": 30},
        "Versão mínima": {"rich_text": [{"text": {"content": "10 min"}}]},
    }


async def test_create_posts_to_the_tasks_database(monkeypatch: pytest.MonkeyPatch) -> None:
    notion, session = make(monkeypatch, FakeResponse(200, {"id": "new", **ROW}))
    task = await notion.create(
        date(2026, 11, 30),
        start="18:00",
        minutes=40,
        title="Corrida C1",
        kind="Saúde",
        minimum="",
        notes="",
    )
    method, url, body = session.calls[0]
    assert (method, url) == ("POST", "https://api.notion.com/v1/pages")
    assert body["parent"] == {"database_id": "db"}
    assert body["properties"]["Status"] == {"select": {"name": "Planejada"}}
    assert body["properties"]["Tipo"] == {"select": {"name": "Saúde"}}
    assert task.id == "new"


async def test_create_rejects_an_unreadable_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    notion, _ = make(monkeypatch, FakeResponse(200, {"properties": {}}))
    with pytest.raises(RoutineSourceError):
        await notion.create(
            date(2026, 11, 30), start="", minutes=None, title="x", kind="Go", minimum="", notes=""
        )


async def test_a_failed_write_is_a_routine_source_error(monkeypatch: pytest.MonkeyPatch) -> None:
    notion, _ = make(monkeypatch, FakeResponse(403))
    with pytest.raises(RoutineSourceError):
        await notion.set_status("pg-1", "Feita")
