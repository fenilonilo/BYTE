from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.api import deps
from app.application.triggers import BillDue, BlockDone, HabitOffer, HolidayEve, RunWeather
from app.domain.tools import ToolCall
from tests.fakes.plans import GO, RUN
from tests.fakes.world import TOKEN

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_nothing_configured_builds_only_the_local_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("BYTE_NOTION_TOKEN", "BYTE_FINFLOW_MCP_TOKEN", "BYTE_THINQ_ACCESS_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    monkeypatch.setenv("BYTE_BLOCK_ALERTS", "")
    assert [type(t) for t in deps.get_triggers()] == [HolidayEve, HabitOffer]
    assert list(deps.get_questions()._handlers) == ["feriado", "habit"]  # pyright: ignore[reportPrivateUsage]


def test_every_trigger_is_built_and_its_questions_registered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name, text in (("go.md", GO), ("corrida.md", RUN)):
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    monkeypatch.setenv("BYTE_NOTION_TOKEN", "x")
    monkeypatch.setenv("BYTE_NOTION_ROUTINE_PAGE", "page")
    monkeypatch.setenv("BYTE_NOTION_TASKS_DB", "db")
    monkeypatch.setenv("BYTE_PLANS_DIR", str(tmp_path))
    monkeypatch.setenv("BYTE_BLOCK_ALERTS", "corrida@17:55@0,2,4")
    monkeypatch.setenv("BYTE_FINFLOW_MCP_URL", "http://127.0.0.1:9/mcp")
    monkeypatch.setenv("BYTE_FINFLOW_MCP_TOKEN", "x")
    kinds = {type(t) for t in deps.get_triggers()}
    assert kinds == {HolidayEve, HabitOffer, BlockDone, RunWeather, BillDue}
    assert set(deps.get_questions()._handlers) == {"estudo", "feriado", "habit"}  # pyright: ignore[reportPrivateUsage]


async def test_presence_changes_reach_the_presence_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    seen: list[bool] = []

    async def record(arrived: bool) -> None:
        seen.append(arrived)

    monkeypatch.setattr(deps.get_presence_actions(), "presence_changed", record)
    presence = deps.get_presence()
    await presence.announce(arrived=True)
    for task in list(presence._tasks):  # pyright: ignore[reportPrivateUsage]
        await task
    assert seen == [True]


async def test_the_runner_notes_habits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    await deps.get_runner().run(ToolCall("1", "set_light", '{"power": true}'), "c1", None)
    assert [e.action for e in await deps.get_habit_log().entries()] == ["set_light"]
