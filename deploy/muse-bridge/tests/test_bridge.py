# pyright: basic
import asyncio
import json
from contextlib import closing
from pathlib import Path

import pytest
from conftest import NOW, insert
from starlette.testclient import TestClient

import bridge
import task_queue as q

TOKEN = "t" * 40
HOST = "muse.example.ts.net"
ID = "aaaaaaaaaaaa"
MCP_HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "0"},
    },
}


@pytest.fixture
def db(tmp_path: Path) -> str:
    return str(tmp_path / "bridge.db")


@pytest.fixture
def client(db: str):
    app = bridge.build_app(TOKEN, HOST, db, lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


def rpc(client: TestClient, method: str, params: dict | None = None, id: int = 2):
    body = {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=MCP_HEADERS)


def call(client: TestClient, name: str, args: dict | None = None) -> dict:
    r = rpc(client, "tools/call", {"name": name, "arguments": args or {}})
    assert r.status_code == 200
    return json.loads(r.json()["result"]["content"][0]["text"])


def test_health_needs_no_token_and_shows_no_counts(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


@pytest.mark.parametrize("header", [None, "Bearer wrong", f"bearer {TOKEN}", f"Bearer {TOKEN}x"])
def test_mcp_rejects_missing_wrong_and_malformed_tokens(client, header):
    headers = {k: v for k, v in MCP_HEADERS.items() if k != "Authorization"}
    if header:
        headers["Authorization"] = header
    r = client.post("/mcp", json=INIT, headers=headers)
    assert r.status_code == 401
    assert r.json() == {"error": "unauthorized"}


def test_mcp_rejects_token_with_trailing_space(db):
    app = bridge.build_app(TOKEN, HOST, db, lambda: NOW)
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent.append(msg)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": [(b"authorization", f"Bearer {TOKEN} ".encode())],
    }
    asyncio.run(_call(app, scope, receive, send))
    assert sent[0]["status"] == 401


def test_mcp_rejects_unknown_host(client):
    r = client.post("/mcp", json=INIT, headers={**MCP_HEADERS, "Host": "evil.example"})
    assert r.status_code == 421


def test_mcp_accepts_public_funnel_host(client):
    r = client.post("/mcp", json=INIT, headers={**MCP_HEADERS, "Host": f"{HOST}:10000"})
    assert r.status_code == 200


def test_round_trip(client, db):
    with closing(q.connect(db)) as con:
        insert(con, ID, NOW)
    assert rpc(client, "initialize", INIT["params"], id=1).status_code == 200
    got = call(client, "take_next_task")
    assert got["empty"] is False
    assert got["task_id"] == ID
    assert call(client, "submit_result", {"task_id": ID, "result": "feito"}) == {"ok": True}
    with closing(q.connect(db)) as con:
        row = con.execute("SELECT status, result FROM tasks WHERE id=?", (ID,)).fetchone()
    assert tuple(row) == ("done", "feito")
    again = call(client, "submit_result", {"task_id": ID, "result": "x"})
    assert again["ok"] is False
    assert again["error"] == "Tarefa inexistente, já concluída ou não reservada."


def test_empty_queue_and_failure_and_status(client, db):
    assert call(client, "take_next_task") == {"empty": True}
    with closing(q.connect(db)) as con:
        insert(con, ID, NOW)
    call(client, "take_next_task")
    assert call(client, "report_failure", {"task_id": ID, "reason": "boom"}) == {"ok": True}
    assert call(client, "queue_status")["failed"] == 1


def test_tools_list_is_exactly_four(client):
    tools = rpc(client, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == {
        "take_next_task",
        "submit_result",
        "report_failure",
        "queue_status",
    }


def test_refuses_short_token(monkeypatch):
    monkeypatch.setenv("MUSE_BRIDGE_TOKEN", "x" * 31)
    with pytest.raises(SystemExit):
        bridge.main()


async def _call(app, scope, receive, send):
    await app(scope, receive, send)


@pytest.mark.parametrize("bad", ["aaaaaaaaaaaa\n", "a" * 13, "AAAAAAAAAAAA", ""])
def test_malformed_task_id_is_refused_without_touching_queue(client, db, bad):
    with closing(q.connect(db)) as con:
        insert(con, ID, NOW)
    call(client, "take_next_task")
    sub = call(client, "submit_result", {"task_id": bad, "result": "x"})
    assert sub == {"ok": False, "error": "Tarefa inexistente, já concluída ou não reservada."}
    assert call(client, "report_failure", {"task_id": bad, "reason": "x"}) == {"ok": False}
    with closing(q.connect(db)) as con:
        assert con.execute("SELECT status FROM tasks").fetchone()[0] == "running"


@pytest.mark.parametrize("path", ["/health/", "/foo", "/mcp/"])
def test_other_paths_need_token(client, path):
    assert client.get(path).status_code == 401


def test_websocket_scope_is_refused(db):
    app = bridge.build_app(TOKEN, HOST, db, lambda: NOW)
    sent: list[dict] = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(msg):
        sent.append(msg)

    scope = {"type": "websocket", "path": "/mcp", "headers": []}
    asyncio.run(_call(app, scope, receive, send))
    assert sent == [{"type": "websocket.close", "code": 1008}]


def test_refuses_empty_public_host(monkeypatch):
    monkeypatch.setenv("MUSE_BRIDGE_TOKEN", "x" * 32)
    monkeypatch.delenv("MUSE_BRIDGE_PUBLIC_HOST", raising=False)
    with pytest.raises(SystemExit, match="MUSE_BRIDGE_PUBLIC_HOST"):
        bridge.main()
