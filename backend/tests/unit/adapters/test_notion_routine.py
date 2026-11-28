from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Self

import aiohttp
import pytest

from app.adapters.notion.notion_routine import NotionRoutine, block_line, parse_task
from app.domain.exceptions import RoutineSourceError


def text(value: str) -> list[dict[str, str]]:
    return [{"plain_text": value}]


def block(kind: str, value: str, **extra: Any) -> dict[str, Any]:
    return {"id": f"b-{value}", "type": kind, kind: {"rich_text": text(value), **extra}, **extra}


ROW: dict[str, Any] = {
    "properties": {
        "Task": {"type": "title", "title": text("Corrida C1")},
        "Data": {"type": "date", "date": {"start": "2026-11-30"}},
        "Início": {"type": "rich_text", "rich_text": text("18:00")},
        "Duração (min)": {"type": "number", "number": 40},
        "Tipo": {"type": "select", "select": {"name": "Saúde"}},
        "Status": {"type": "select", "select": None},
        "Versão mínima": {"type": "rich_text", "rich_text": text("15 min caminhando")},
        "Notas": {"type": "rich_text", "rich_text": []},
    }
}


@pytest.mark.unit
def test_parse_task_reads_every_column() -> None:
    task = parse_task(ROW)
    assert task is not None
    assert (task.day, task.start, task.minutes, task.title) == (
        date(2026, 11, 30),
        "18:00",
        40,
        "Corrida C1",
    )
    assert (task.kind, task.status, task.minimum, task.notes) == (
        "Saúde",
        "",
        "15 min caminhando",
        "",
    )


@pytest.mark.unit
def test_a_row_without_a_date_is_skipped() -> None:
    assert parse_task({"properties": {"Task": {"type": "title", "title": text("x")}}}) is None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "line"),
    [
        (block("heading_2", "Fixos"), "### Fixos"),
        (block("bulleted_list_item", "Daily 10:00"), "- Daily 10:00"),
        (block("to_do", "Corrida", checked=True), "- [feito] Corrida"),
        (block("paragraph", ""), ""),
        ({"type": "child_database", "child_database": {"title": "Tasks"}}, ""),
    ],
)
def test_block_line(raw: dict[str, Any], line: str) -> None:
    assert block_line(raw) == line


@dataclass
class FakeResponse:
    status: int
    body: dict[str, Any] = field(default_factory=dict[str, Any])

    async def json(self) -> dict[str, Any]:
        return self.body

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


@dataclass
class FakeSession:
    replies: list[FakeResponse | Exception]
    calls: list[tuple[str, str, Any]] = field(default_factory=list[tuple[str, str, Any]])

    def request(self, method: str, url: str, json: Any = None) -> FakeResponse:
        self.calls.append((method, url, json))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def make(
    monkeypatch: pytest.MonkeyPatch, *replies: FakeResponse | Exception
) -> tuple[NotionRoutine, FakeSession]:
    session = FakeSession(list(replies))
    notion = NotionRoutine("t", "page", "db")
    monkeypatch.setattr(notion, "_http", lambda: session)
    return notion, session


@pytest.mark.unit
async def test_notes_descend_into_nested_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    parent = {**block("bulleted_list_item", "Seg-sex"), "has_children": True}
    page = {"type": "child_page", "child_page": {"title": "Biblioteca"}, "has_children": True}
    notion, session = make(
        monkeypatch,
        FakeResponse(200, {"results": [block("heading_1", "Rotina"), parent, page]}),
        FakeResponse(200, {"results": [block("bulleted_list_item", "18:00 corrida")]}),
    )
    notes = await notion.notes()
    assert notes == "### Rotina\n- Seg-sex\n  - 18:00 corrida"
    assert [c[1].rsplit("/", 2)[-2] for c in session.calls] == ["page", "b-Seg-sex"]


@pytest.mark.unit
async def test_tasks_query_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    notion, session = make(monkeypatch, FakeResponse(200, {"results": [ROW, {"properties": {}}]}))
    tasks = await notion.tasks(date(2026, 11, 30), date(2026, 12, 14))
    assert [t.title for t in tasks] == ["Corrida C1"]
    method, url, body = session.calls[0]
    assert (method, url) == ("POST", "https://api.notion.com/v1/databases/db/query")
    assert body["filter"]["and"][1] == {"property": "Data", "date": {"before": "2026-12-14"}}


@pytest.mark.unit
@pytest.mark.parametrize(
    "reply", [FakeResponse(401), aiohttp.ClientConnectionError("down"), TimeoutError()]
)
async def test_failures_become_routine_source_errors(
    monkeypatch: pytest.MonkeyPatch, reply: FakeResponse | Exception
) -> None:
    notion, _ = make(monkeypatch, reply)
    with pytest.raises(RoutineSourceError):
        await notion.notes()
