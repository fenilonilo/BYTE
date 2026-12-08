from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.api import deps
from app.api.control import router
from app.api.errors import install_error_handlers
from app.application.pending_actions import PendingActionStore
from app.application.tool_runner import ToolRunner
from app.application.tools.catalog import build_tool_registry
from app.domain.actions import Repeat, ScheduledAction
from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings

AUTH = {"Authorization": f"Bearer {TOKEN}"}
P = "/api/v1"
NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)


class Env:
    def __init__(self) -> None:
        self.store = InMemoryActions()
        registry = build_tool_registry(
            InMemoryLight(),
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
            actions=(self.store, lambda: NOW),
        )
        runner = ToolRunner(registry, PendingActionStore(FakeClock()), RecordingLogger())
        app = FastAPI()
        app.include_router(router, prefix=P)
        install_error_handlers(app)
        app.dependency_overrides[deps.get_settings] = make_settings
        app.dependency_overrides[deps.get_runner] = lambda: runner
        app.dependency_overrides[deps.get_pending] = lambda: PendingActionStore(FakeClock())
        app.dependency_overrides[deps.get_action_store] = lambda: self.store
        self.client = TestClient(app)


@pytest.mark.unit
def test_actions_need_the_token() -> None:
    assert Env().client.get(f"{P}/actions").status_code == 401


@pytest.mark.unit
def test_list_then_cancel() -> None:
    env = Env()
    at = NOW + timedelta(minutes=30)
    asyncio.run(
        env.store.put(ScheduledAction("a1", "set_light", {"power": False}, at, "luz", Repeat.DAILY))
    )
    body = env.client.get(f"{P}/actions", headers=AUTH).json()
    assert body["actions"] == [
        {
            "id": "a1",
            "tool": "set_light",
            "label": "luz",
            "at": "2026-10-21T12:30:00Z",
            "repeat": "daily",
        }
    ]
    done = env.client.delete(f"{P}/actions/a1", headers=AUTH)
    assert done.status_code == 200
    assert done.json()["status"] == "done"
    assert env.client.get(f"{P}/actions", headers=AUTH).json() == {"actions": []}


@pytest.mark.unit
def test_cancel_unknown_is_422() -> None:
    assert Env().client.delete(f"{P}/actions/nada", headers=AUTH).status_code == 422
