from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_scenes import JsonScenes
from app.adapters.files.json_state import JsonState
from app.application.focus import Focus
from app.application.tool import Tool
from app.application.tools.focus import SetFocus
from app.domain.exceptions import ToolArgumentError
from app.domain.scenes import Scene, SceneStep
from app.domain.tools import ToolSpec
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 5, tzinfo=UTC)
ON = "Foco até às 15 e 30."


class Run(Tool):
    spec = ToolSpec(name="run_scene", description="", parameters={}, segment="home")

    def __init__(self, result: str | Exception | None = "cena foco: 1 ok") -> None:
        self.result = result
        self.names: list[object] = []

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        self.names.append(args["name"])
        if isinstance(self.result, Exception):
            raise self.result
        if self.result is None:
            await asyncio.Event().wait()
        return str(self.result)


async def _tool(tmp_path: Path, run: Run, *scenes: str) -> SetFocus:
    store = JsonScenes(tmp_path / "s.json")
    for name in scenes:
        await store.put(Scene(name, (SceneStep("set_light", {"power": False}),)))
    focus = Focus(
        JsonState(tmp_path / "state"),
        lambda: NOW,
        reminders=JsonReminderStore(tmp_path / "r.json"),
        log=RecordingLogger(),
    )
    return SetFocus(focus, (store, run, 0.01))


async def test_starts_and_stops(tmp_path: Path) -> None:
    run = Run()
    tool = await _tool(tmp_path, run, "Foco")
    assert await tool.execute({"minutes": 25}, "k") == ON
    assert run.names == ["Foco"]
    assert await tool.execute({"minutes": 0}, "k") == "Foco encerrado."
    assert await tool.execute({"minutes": 0}, "k") == "Não há foco ativo."
    assert run.names == ["Foco"]


async def test_without_a_focus_scene_says_nothing_about_it(tmp_path: Path) -> None:
    run = Run()
    tool = await _tool(tmp_path, run, "cinema")
    assert await tool.execute({"minutes": 25}, "k") == ON
    assert run.names == []


@pytest.mark.parametrize(
    ("result", "note"),
    [
        (RuntimeError("boom"), "A cena foco não rodou."),
        ("cena foco: 0 ok, falhou: set_light", "A cena foco não rodou por inteiro."),
        (None, "Não sei se a cena foco rodou."),
    ],
)
async def test_a_failing_scene_never_stops_the_focus(
    tmp_path: Path, result: str | Exception | None, note: str
) -> None:
    tool = await _tool(tmp_path, Run(result), "foco")
    assert await tool.execute({"minutes": 25}, "k") == f"{ON} {note}"


@pytest.mark.parametrize("minutes", [-1, 181, None, True, "25"])
async def test_minutes_are_validated(tmp_path: Path, minutes: object) -> None:
    tool = await _tool(tmp_path, Run())
    with pytest.raises(ToolArgumentError):
        await tool.execute({"minutes": minutes}, "k")


def test_spec() -> None:
    assert (SetFocus.spec.name, SetFocus.spec.segment) == ("focus", "agenda")
