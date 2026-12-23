from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from app.adapters.memory.in_memory_weather import InMemoryWeather
from app.api import deps
from app.domain.exceptions import ConfigError
from app.domain.phrases import PHRASES
from main import app
from tests.fakes.embedder import FakeEmbedder

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

P = "/api/v1"
AUTH = {"Authorization": "Bearer " + "k" * 32}
DEAD = "http://127.0.0.1:1"
HOSTILE = {
    "BYTE_BLOCK_ALERTS": "go@99:99@0",
    "BYTE_WEEKLY_REPORT": "nope",
    "BYTE_BRIEFING_DAYS": "9",
    "BYTE_TIMEZONE": "Mars/Olympus",
    "BYTE_FINFLOW_TIMEOUT": "abc",
    "BYTE_PLANS_DIR": "/nonexistent/plans",
    "BYTE_ROUTINE_PATH": "/nonexistent/rotina.md",
    "BYTE_PIPER_MODEL": "/nonexistent/voice.onnx",
    "BYTE_HOST_STATUS_PATH": "/nonexistent/host.json",
    "BYTE_FINFLOW_MCP_URL": DEAD,
    "BYTE_FINFLOW_MCP_TOKEN": "x",
    "BYTE_NTFY_URL": DEAD,
    "BYTE_SAUDE_URL": DEAD,
    "BYTE_DATABASE_URL": "postgresql+asyncpg://u:p@127.0.0.1:1/db",
    "BYTE_NOTION_TOKEN": "secret-notion",
}


@pytest.fixture(autouse=True)
def hostile_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (
        "BYTE_OPENAI_API_KEY",
        "BYTE_GEMINI_API_KEY",
        "BYTE_PROJECTS",
        "BYTE_SAUDE_PASSWORD",
        "BYTE_TUYA_LIGHTS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BYTE_API_TOKEN", "k" * 32)
    for name, value in HOSTILE.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(deps, "get_embedder", FakeEmbedder)  # no model download
    monkeypatch.setattr(deps, "get_weather", InMemoryWeather)  # never the real Open-Meteo


def test_a_hostile_env_still_boots_and_diagnostics_lists_every_problem() -> None:
    with TestClient(app) as client:
        assert client.get(f"{P}/health").status_code == 200
        assert client.get(f"{P}/state", headers=AUTH).status_code == 200
        res = client.get(f"{P}/diagnostics?refresh=1", headers=AUTH)
        assert res.status_code == 200
        body = res.json()
    items = {i["key"]: i for i in body["items"]}
    assert body["ok"] is False
    for field in ("block_alerts", "weekly_report", "briefing_days", "timezone", "finflow_timeout"):
        assert items[f"config.{field}"]["status"] == "error"
    assert items["model"]["reason"] == "falta BYTE_OPENAI_API_KEY"
    for key in ("plans", "speech", "finance", "postgres"):
        assert items[key]["status"] == "error", key
    assert items["health"]["reason"] == "falta BYTE_SAUDE_PASSWORD"
    assert items["notion"]["reason"].startswith("falta BYTE_NOTION_ROUTINE_PAGE")
    assert items["host"]["status"] == "degraded"
    assert items["push"]["status"] == "ok"
    assert items["lights"]["status"] == "off"
    assert "secret-notion" not in res.text


def test_without_a_model_chat_answers_503_but_the_fast_path_still_runs() -> None:
    with TestClient(app) as client:
        fast = client.post(f"{P}/messages", json={"content": "apaga a luz"}, headers=AUTH)
        slow = client.post(f"{P}/messages", json={"content": "conte uma piada"}, headers=AUTH)
    assert fast.status_code == 200
    assert fast.json()["content"] in PHRASES["light_off"]
    assert slow.status_code == 503
    assert slow.json()["detail"] == "modelo indisponível: falta BYTE_OPENAI_API_KEY"


def test_diagnostics_by_fast_path_and_tool() -> None:
    with TestClient(app) as client:
        res = client.post(f"{P}/messages", json={"content": "diagnóstico"}, headers=AUTH)
    assert res.status_code == 200
    assert res.json()["content"].startswith("Com problema:")
    assert len(res.json()["content"]) <= 400


def test_live_closes_with_a_clear_reason_when_there_is_no_model() -> None:
    with (
        TestClient(app) as client,
        client.websocket_connect(f"{P}/live", subprotocols=["bearer", "k" * 32]) as ws,
    ):
        msg = ws.receive_json()
        assert msg == {
            "type": "error",
            "code": "model_unavailable",
            "detail": "modelo indisponível: falta BYTE_OPENAI_API_KEY",
        }


def test_diagnostics_route_needs_the_token() -> None:
    with TestClient(app) as client:
        assert client.get(f"{P}/diagnostics").status_code == 401


def test_a_short_token_still_refuses_to_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", "short")
    with pytest.raises(ConfigError, match="api_token"), TestClient(app):
        pass
