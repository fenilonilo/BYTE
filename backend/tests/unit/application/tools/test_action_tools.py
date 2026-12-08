from __future__ import annotations

import json
from datetime import timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.in_memory_scenes import InMemoryScenes
from app.application.tools.catalog import build_tool_registry
from app.domain.actions import Repeat
from app.domain.exceptions import ActionNotFoundError, ToolArgumentError
from tests.fakes.clock import WALL
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from app.application.tool import Tool

BRT = timezone(timedelta(hours=-3))
NOW = WALL.astimezone(BRT)  # 2026-10-21 09:00 -03:00
LIGHT_OFF = json.dumps({"name": "sala", "power": False})


class Setup:
    def __init__(self) -> None:
        self.store = InMemoryActions()
        self.registry = build_tool_registry(
            InMemoryLight(("sala",)),
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
            scenes=(InMemoryScenes(), RecordingLogger(), 1.0),
            actions=(self.store, lambda: NOW),
        )

    def tool(self, name: str) -> Tool:
        return self.registry.get(name)

    async def schedule(self, **args: object) -> str:
        key = str(args.pop("key", "k"))
        return await self.tool("schedule_action").execute(args, key)


@pytest.fixture
def s() -> Setup:
    return Setup()


@pytest.mark.unit
async def test_schedule_in_minutes(s: Setup) -> None:
    out = await s.schedule(tool="set_light", args=LIGHT_OFF, in_minutes=30, label="luz da sala")
    (saved,) = await s.store.all()
    assert saved.at == NOW + timedelta(minutes=30)
    assert saved.repeat is Repeat.NONE
    assert saved.args == {"name": "sala", "power": False}
    assert out == "agendado: luz da sala 21/10 09:30"


@pytest.mark.unit
async def test_schedule_at_naive_time_uses_owner_zone_and_repeat(s: Setup) -> None:
    await s.schedule(tool="set_light", args=LIGHT_OFF, at="2026-10-22T06:50:00", repeat="weekdays")
    (saved,) = await s.store.all()
    assert saved.at == NOW.replace(day=22, hour=6, minute=50)
    assert saved.repeat is Repeat.WEEKDAYS


@pytest.mark.unit
async def test_label_defaults_to_a_code_summary(s: Setup) -> None:
    await s.schedule(tool="set_light", args=LIGHT_OFF, in_minutes=5)
    (saved,) = await s.store.all()
    assert saved.label == "set_light sala"


@pytest.mark.unit
async def test_same_key_does_not_schedule_twice(s: Setup) -> None:
    await s.schedule(tool="set_light", args=LIGHT_OFF, in_minutes=5)
    await s.schedule(tool="set_light", args=LIGHT_OFF, in_minutes=5)
    assert len(await s.store.all()) == 1


@pytest.mark.unit
@pytest.mark.parametrize(
    "args",
    [
        {"tool": "delete_event", "args": "{}", "in_minutes": 5},  # not on the allowlist
        {"tool": "add_expense", "args": "{}", "in_minutes": 5},  # asks for confirmation
        {"tool": "nao_existe", "args": "{}", "in_minutes": 5},
        {"tool": "set_light", "args": "{nope", "in_minutes": 5},
        {"tool": "set_light", "args": "[1]", "in_minutes": 5},
        {"tool": "set_light", "args": LIGHT_OFF},  # no time
        {"tool": "set_light", "args": LIGHT_OFF, "in_minutes": 5, "at": "2026-10-22T06:50:00"},
        {"tool": "set_light", "args": LIGHT_OFF, "in_minutes": 0},
        {"tool": "set_light", "args": LIGHT_OFF, "at": "2026-10-20T06:50:00"},  # the past
        {"tool": "set_light", "args": LIGHT_OFF, "at": "amanhã"},
        {"tool": "set_light", "args": LIGHT_OFF, "in_minutes": 5, "repeat": "monthly"},
    ],
)
async def test_invalid_requests_are_refused_and_store_nothing(
    s: Setup, args: dict[str, object]
) -> None:
    with pytest.raises(ToolArgumentError):
        await s.schedule(**args)
    assert await s.store.all() == ()


@pytest.mark.unit
async def test_run_scene_is_schedulable(s: Setup) -> None:
    await s.schedule(tool="run_scene", args='{"name": "boa noite"}', in_minutes=5)
    assert len(await s.store.all()) == 1


@pytest.mark.unit
async def test_run_scene_without_scenes_registered_is_refused() -> None:
    registry = build_tool_registry(
        InMemoryLight(),
        InMemoryClimate(),
        InMemoryMusic(),
        InMemoryCalendar(),
        InMemoryExpenses(),
        actions=(InMemoryActions(), lambda: NOW),
    )
    with pytest.raises(ToolArgumentError):
        await registry.get("schedule_action").execute(
            {"tool": "run_scene", "args": "{}", "in_minutes": 5}, "k"
        )


@pytest.mark.unit
async def test_list(s: Setup) -> None:
    assert await s.tool("list_scheduled_actions").execute({}, "k") == "nenhuma ação"
    await s.schedule(key="a", tool="set_light", args=LIGHT_OFF, in_minutes=30, label="luz da sala")
    await s.schedule(
        key="b",
        tool="set_light",
        args=LIGHT_OFF,
        at="2026-10-22T06:50:00",
        repeat="daily",
        label="ar",
    )
    assert await s.tool("list_scheduled_actions").execute({}, "k") == (
        "21/10 09:30 luz da sala; 22/10 06:50 ar (todo dia)"
    )


@pytest.mark.unit
async def test_cancel_by_label_by_id_and_ambiguity(s: Setup) -> None:
    cancel = s.tool("cancel_scheduled_action")
    await s.schedule(key="a", tool="set_light", args=LIGHT_OFF, in_minutes=30, label="luz da sala")
    await s.schedule(
        key="b", tool="set_light", args=LIGHT_OFF, in_minutes=40, label="luz do quarto"
    )
    with pytest.raises(ToolArgumentError, match="mais de uma"):
        await cancel.execute({"label": "luz"}, "k")
    assert await cancel.execute({"label": "Sala"}, "k") == "cancelado: luz da sala"
    (left,) = await s.store.all()
    assert await cancel.execute({"id": left.id}, "k") == f"{left.id} cancelado"
    with pytest.raises(ActionNotFoundError):
        await cancel.execute({"label": "luz"}, "k")
