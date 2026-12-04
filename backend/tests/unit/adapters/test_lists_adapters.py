from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Self

import aiohttp
import pytest

from app.adapters.google.google_tasks import GoogleTasks
from app.adapters.memory.in_memory_lists import InMemoryLists
from app.domain.exceptions import ListError
from tests.contracts.lists_contract import ListsContract

TOKEN = {"access_token": "at", "expires_in": 3600}
BASE = "https://tasks.googleapis.com/tasks/v1"


@dataclass
class FakeResponse:
    status: int
    body: dict[str, Any] = field(default_factory=dict[str, Any])
    content_type: str = "application/json"

    async def json(self) -> dict[str, Any]:
        return self.body

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class TasksServer:
    """Stateful stand-in for the Google Tasks HTTP API: the HTTP boundary, nothing above it."""

    def __init__(self) -> None:
        self.tasks: dict[str, list[dict[str, Any]]] = {"L1": [], "L2": []}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.token_posts = 0
        self.token_status = 200
        self.api_status = 200
        self.api_error: Exception | None = None

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.token_posts += 1
        return FakeResponse(self.token_status, TOKEN)

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        if self.api_error is not None:
            raise self.api_error
        if self.api_status != 200:
            return FakeResponse(self.api_status)
        path = url.removeprefix(BASE)
        if path == "/users/@me/lists":
            return FakeResponse(
                200, {"items": [{"id": "L1", "title": "compras"}, {"id": "L2", "title": "tarefas"}]}
            )
        parts = path.split("/")  # "", "lists", id, "tasks"[, task id]
        rows = self.tasks[parts[2]]
        if method == "GET":
            return FakeResponse(200, {"items": [t for t in rows if t["status"] != "completed"]})
        if method == "POST":
            task = {"id": f"t{len(rows)}{parts[2]}", "status": "needsAction", **kwargs["json"]}
            rows.append(task)
            return FakeResponse(200, task)
        for task in rows:
            if task["id"] == parts[4]:
                task.update(kwargs["json"])
                return FakeResponse(200, task)
        return FakeResponse(404)


def google(
    monkeypatch: pytest.MonkeyPatch, server: TasksServer | None = None
) -> tuple[GoogleTasks, TasksServer]:
    server = server or TasksServer()
    tasks = GoogleTasks("cid", "secret", "refresh")
    monkeypatch.setattr(tasks, "_http", lambda: server)
    return tasks, server


class TestInMemoryLists(ListsContract):
    def make(self) -> InMemoryLists:
        return InMemoryLists()


class TestGoogleTasksContract(ListsContract):
    @pytest.fixture(autouse=True)
    def _patch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.monkeypatch = monkeypatch

    def make(self) -> GoogleTasks:
        return google(self.monkeypatch)[0]


async def test_request_shapes(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks, server = google(monkeypatch)
    item = await tasks.add("compras", "leite")
    await tasks.items("compras")
    await tasks.complete("compras", item.id)
    _, add_url, add = server.calls[1]
    _, list_url, listing = server.calls[3]
    _, patch_url, patch = server.calls[5]
    assert server.calls[1][0] == "POST"
    assert add_url == f"{BASE}/lists/L1/tasks"
    assert add["json"] == {"title": "leite"}
    assert add["headers"] == {"Authorization": "Bearer at"}
    assert list_url == f"{BASE}/lists/L1/tasks"
    assert listing["params"]["showCompleted"] == "false"
    assert server.calls[5][0] == "PATCH"
    assert patch_url == f"{BASE}/lists/L1/tasks/{item.id}"
    assert patch["json"] == {"status": "completed"}


async def test_unknown_list_never_sends_a_task(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks, server = google(monkeypatch)
    with pytest.raises(ListError):
        await tasks.add("cofre", "x")
    assert [c[0] for c in server.calls] == ["GET"]


async def test_http_error_is_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks, server = google(monkeypatch)
    server.api_status = 503
    with pytest.raises(ListError, match="503"):
        await tasks.lists()


async def test_network_error_is_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks, server = google(monkeypatch)
    server.api_error = aiohttp.ClientConnectionError()
    with pytest.raises(ListError, match="unreachable"):
        await tasks.lists()


async def test_token_refresh_failure_is_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks, server = google(monkeypatch)
    server.token_status = 400
    with pytest.raises(ListError, match="token"):
        await tasks.lists()


async def test_token_is_refreshed_once(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks, server = google(monkeypatch)
    await tasks.lists()
    await tasks.lists()
    assert server.token_posts == 1
