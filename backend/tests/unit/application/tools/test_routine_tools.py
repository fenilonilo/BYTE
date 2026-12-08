from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.in_memory_scenes import InMemoryScenes
from app.application.tools.catalog import build_tool_registry
from app.application.tools.routines import parse_clock, parse_days
from app.domain.actions import ACTION_TOOLS, Repeat
from app.domain.exceptions import ToolArgumentError
from app.domain.scenes import SCENE_TOOLS, Scene, SceneStep, check_scene
from tests.fakes.logger import RecordingLogger
from tests.unit.application.test_briefing import MemReminders, make

BRT = timezone(timedelta(hours=-3))
NOW = datetime(2026, 12, 4, 20, 0, tzinfo=BRT)  # Friday


class Rig:
    def __init__(self, *, with_briefing: bool = True) -> None:
        self.reminders = MemReminders()
        self.scenes = InMemoryScenes()
        self.actions = InMemoryActions()
        self.registry = build_tool_registry(
            InMemoryLight(("sala", "quarto")),
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
            reminders=(self.reminders, lambda: NOW),
            scenes=(self.scenes, RecordingLogger(), 1.0),
            actions=(self.actions, lambda: NOW),
            briefing=make(store=MemReminders()) if with_briefing else None,
        )

    async def run(self, tool: str, **args: object) -> str:
        return await self.registry.get(tool).execute(args, "k")


@pytest.mark.unit
async def test_say_puts_a_hidden_reminder_due_now() -> None:
    r = Rig()
    assert await r.run("say", text="Olá") == "falando"
    (item,) = await r.reminders.all()
    assert item.text == "Olá"
    assert item.at == NOW
    assert not item.is_owned


@pytest.mark.unit
async def test_say_expands_the_briefing_placeholder() -> None:
    r = Rig()
    await r.run("say", text="{briefing}")
    (item,) = await r.reminders.all()
    assert "Hoje é" in item.text


@pytest.mark.unit
async def test_say_briefing_without_one_is_an_argument_error() -> None:
    with pytest.raises(ToolArgumentError):
        await Rig(with_briefing=False).run("say", text="{briefing}")


@pytest.mark.unit
def test_say_is_allowed_in_scenes_and_scheduled_actions() -> None:
    assert "say" in SCENE_TOOLS
    assert "say" in ACTION_TOOLS
    check_scene(Scene("x", (SceneStep("say", {"text": "oi"}),)))


@pytest.mark.unit
async def test_setup_acordar_creates_scene_and_weekday_action() -> None:
    r = Rig()
    out = await r.run("setup_routine", kind="acordar", time="9:30")
    assert out == "rotina acordar às 09:30"
    (scene,) = await r.scenes.all()
    assert [s.tool for s in scene.steps] == ["set_light", "set_light", "set_climate", "say", "say"]
    assert scene.steps[-1].args == {"text": "{briefing}"}
    (action,) = await r.actions.all()
    assert (action.tool, action.args, action.repeat) == (
        "run_scene",
        {"name": "acordar"},
        Repeat.WEEKDAYS,
    )
    assert action.at == datetime(2026, 12, 7, 9, 30, tzinfo=BRT)  # Friday night -> Monday


@pytest.mark.unit
async def test_acordar_scene_runs_and_speaks() -> None:
    r = Rig()
    await r.run("setup_routine", kind="acordar", time="09:30")
    assert "falhou" not in await r.run("run_scene", name="acordar")
    assert len(await r.reminders.all()) == 2  # greeting + briefing


@pytest.mark.unit
async def test_setup_dormir_schedules_pre_sleep_across_midnight() -> None:
    r = Rig()
    await r.run("setup_routine", kind="dormir", time="00:10")
    assert {s.name for s in await r.scenes.all()} == {"pré-sono", "dormir"}
    by_label = {a.label: a for a in await r.actions.all()}
    assert by_label["rotina pré-sono"].at == datetime(2026, 12, 4, 23, 55, tzinfo=BRT)
    assert by_label["rotina dormir"].at == datetime(2026, 12, 5, 0, 10, tzinfo=BRT)
    assert by_label["rotina dormir"].repeat is Repeat.DAILY
    off = next(s for s in await r.scenes.all() if s.name == "dormir")
    assert SceneStep("control_music", {"paused": True}) in off.steps


@pytest.mark.unit
async def test_setup_again_replaces_instead_of_duplicating() -> None:
    r = Rig()
    await r.run("setup_routine", kind="dormir", time="01:00")
    await r.run("setup_routine", kind="dormir", time="02:00", days="weekends")
    actions = await r.actions.all()
    assert len(actions) == 2
    assert {a.repeat for a in actions} == {Repeat.WEEKENDS}
    assert len(await r.scenes.all()) == 2


@pytest.mark.unit
async def test_setup_rejects_bad_kind_and_time() -> None:
    r = Rig()
    with pytest.raises(ToolArgumentError):
        await r.run("setup_routine", kind="almoçar", time="09:00")
    with pytest.raises(ToolArgumentError):
        await r.run("setup_routine", kind="acordar", time="25:00")


@pytest.mark.unit
def test_parse_helpers() -> None:
    assert parse_clock("1").hour == 1
    assert parse_clock("23:59").minute == 59
    assert parse_days("Dias úteis", Repeat.DAILY) is Repeat.WEEKDAYS
    assert parse_days("fim de semana", Repeat.DAILY) is Repeat.WEEKENDS
    assert parse_days(None, Repeat.DAILY) is Repeat.DAILY
    with pytest.raises(ToolArgumentError):
        parse_days("terça", Repeat.DAILY)
    with pytest.raises(ToolArgumentError):
        parse_clock("9h")
