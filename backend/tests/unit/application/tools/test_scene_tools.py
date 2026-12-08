from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.in_memory_scenes import InMemoryScenes
from app.application.tools.catalog import build_tool_registry
from app.application.tools.scenes import HomeStatus, resolve_scene
from app.domain.climate import ClimateChange
from app.domain.exceptions import LightError, MusicError, ToolArgumentError
from app.domain.light import Color, LightChange
from app.domain.scenes import Scene, SceneStep
from tests.fakes.logger import RecordingLogger
from tests.unit.api.test_control import OfflineLight

if TYPE_CHECKING:
    from app.application.tool import Tool
    from app.domain.light import LightState
    from app.domain.music import PlaybackState


class Home:
    def __init__(
        self,
        light: InMemoryLight | None = None,
        music: InMemoryMusic | None = None,
        step_timeout: float = 1.0,
    ) -> None:
        self.light = light or InMemoryLight(("sala", "quarto"))
        self.climate = InMemoryClimate()
        self.music = music or InMemoryMusic()
        self.scenes = InMemoryScenes()
        self.log = RecordingLogger()
        self.registry = build_tool_registry(
            self.light,
            self.climate,
            self.music,
            InMemoryCalendar(),
            InMemoryExpenses(),
            scenes=(self.scenes, self.log, step_timeout),
        )

    def tool(self, name: str) -> Tool:
        return self.registry.get(name)

    async def run(self, tool: str, **args: object) -> str:
        return await self.tool(tool).execute(args, "k")


def steps(*pairs: tuple[str, dict[str, object]]) -> tuple[SceneStep, ...]:
    return tuple(SceneStep(t, a) for t, a in pairs)


@pytest.mark.unit
async def test_run_scene_runs_every_step() -> None:
    home = Home()
    await home.scenes.put(
        Scene(
            "boa noite",
            steps(
                ("set_light", {"name": "sala", "power": True}),
                ("set_light", {"name": "quarto", "power": True}),
                ("control_music", {"paused": True}),
            ),
        )
    )
    assert await home.run("run_scene", name="Boa Noite") == "cena boa noite: 3 ok"
    assert (await home.light.get_state("quarto")).power


@pytest.mark.unit
async def test_run_scene_steps_run_concurrently() -> None:
    class Slow(InMemoryLight):
        async def apply(self, device: str, change: LightChange) -> LightState:
            await asyncio.sleep(0.3)
            return await super().apply(device, change)

    home = Home(Slow(("sala", "quarto")))
    await home.scenes.put(
        Scene(
            "x",
            steps(
                ("set_light", {"name": "sala", "power": True}),
                ("set_light", {"name": "quarto", "power": True}),
            ),
        )
    )
    loop = asyncio.get_running_loop()
    start = loop.time()
    await home.run("run_scene", name="x")
    assert loop.time() - start < 0.55


@pytest.mark.unit
async def test_a_failing_step_does_not_stop_the_others() -> None:
    home = Home()
    await home.scenes.put(
        Scene(
            "x",
            steps(
                ("set_light", {"name": "sala", "power": True}),
                ("set_climate", {"mode": "bogus"}),
            ),
        )
    )
    assert await home.run("run_scene", name="x") == "cena x: 1 ok, falhou: set_climate"
    assert (await home.light.get_state("sala")).power


@pytest.mark.unit
async def test_a_slow_step_times_out_alone() -> None:
    class Stuck(InMemoryMusic):
        async def apply(self, change: object) -> PlaybackState:
            await asyncio.sleep(5)
            return await super().apply(change)  # type: ignore[arg-type]

    home = Home(music=Stuck(), step_timeout=0.05)
    await home.scenes.put(
        Scene(
            "x",
            steps(
                ("control_music", {"paused": True}),
                ("set_light", {"name": "sala", "power": True}),
            ),
        )
    )
    assert await home.run("run_scene", name="x") == "cena x: 1 ok, falhou: control_music"


@pytest.mark.unit
async def test_unknown_and_confirming_tools_are_skipped_and_logged() -> None:
    home = Home()
    await home.scenes.put(Scene("ok", steps(("set_light", {"name": "sala", "power": True}))))
    # a hand-edited file can hold anything: write it behind the port's back
    home.scenes._items["x"] = Scene(  # type: ignore[attr-defined]
        "x",
        steps(
            ("delete_event", {"event_id": "1"}),
            ("nao_existe", {}),
            ("set_light", {"name": "sala", "power": True}),
        ),
    )
    assert await home.run("run_scene", name="x") == "cena x: 1 ok"
    assert home.log.names().count("scene.step_skipped") == 2


@pytest.mark.unit
async def test_unknown_or_ambiguous_scene_lists_the_names() -> None:
    home = Home()
    for n in ("boa noite", "boa tarde"):
        await home.scenes.put(Scene(n, steps(("set_light", {"name": "sala", "power": False}))))
    for query in ("cinema", "boa"):
        with pytest.raises(ToolArgumentError, match="boa noite; boa tarde"):
            await home.run("run_scene", name=query)
    assert await home.run("run_scene", name="BOA NOITE") == "cena boa noite: 1 ok"


@pytest.mark.unit
async def test_list_scenes() -> None:
    home = Home()
    assert await home.run("list_scenes") == "nenhuma"
    await home.scenes.put(Scene("a", steps(("set_light", {"name": "sala", "power": False}))))
    await home.scenes.put(Scene("b", steps(("set_light", {"name": "sala", "power": False}))))
    assert await home.run("list_scenes") == "a; b"


@pytest.mark.unit
async def test_save_scene_snapshots_lights_and_climate() -> None:
    home = Home()
    await home.light.apply("sala", LightChange(power=True, brightness=40))
    await home.light.apply("quarto", LightChange(power=True, color=Color(120, 80, 60)))
    await home.climate.apply("ar-condicionado", ClimateChange(power=True, target_temperature=22.0))
    out = await home.run("save_scene", name="Cinema")
    (scene,) = await home.scenes.all()
    assert out == "cena Cinema salva: 3 passos"
    by_name = {s.args["name"]: s for s in scene.steps}
    assert by_name["sala"].args == {
        "name": "sala",
        "power": True,
        "brightness": 40,
        "color_temperature": 50,
    }
    assert by_name["quarto"].args["hue"] == 120
    assert by_name["ar-condicionado"].tool == "set_climate"
    assert by_name["ar-condicionado"].args["target_temperature"] == 22.0
    # the saved scene replays
    await home.light.apply("sala", LightChange(power=False))
    await home.run("run_scene", name="cinema")
    assert (await home.light.get_state("sala")).brightness == 40


@pytest.mark.unit
async def test_save_scene_overwrites_the_same_name_and_skips_offline_lamps() -> None:
    class Half(InMemoryLight):
        async def get_state(self, device: str) -> LightState:
            if device == "quarto":
                raise LightError("fora")
            return await super().get_state(device)

    home = Home(Half(("sala", "quarto")))
    await home.run("save_scene", name="Boa Noite")
    await home.run("save_scene", name="boa noite")
    (scene,) = await home.scenes.all()
    assert scene.name == "Boa Noite"
    assert {s.args["name"] for s in scene.steps if s.tool == "set_light"} == {"sala"}


@pytest.mark.unit
async def test_delete_scene_asks_for_confirmation_then_removes() -> None:
    home = Home()
    await home.scenes.put(Scene("a", steps(("set_light", {"name": "sala", "power": False}))))
    tool = home.tool("delete_scene")
    assert tool.needs_confirmation({"name": "a"})
    assert "a" in tool.summarize({"name": "a"})
    assert await tool.execute({"name": "a"}, "k") == "cena a apagada"
    assert await home.scenes.all() == ()


@pytest.mark.unit
async def test_home_status_marks_a_failing_device() -> None:
    class Dead(InMemoryMusic):
        async def state(self) -> PlaybackState:
            raise MusicError("fora")

    home = Home(OfflineLight(("sala",)), Dead())
    out = await HomeStatus(home.light, home.climate, home.music).execute({}, "k")
    assert out == "sala: indisponível; ar-condicionado: desligado; música: indisponível"


@pytest.mark.unit
async def test_home_status_reads_everything() -> None:
    home = Home()
    await home.light.apply("sala", LightChange(power=True, brightness=70))
    out = await home.run("home_status")
    assert out.startswith("sala: ligada 70%; quarto: desligada; ar-condicionado: ")
    assert out.endswith("música: parada")


@pytest.mark.unit
def test_an_exact_name_wins_over_a_longer_one() -> None:
    step = SceneStep("set_light", {"power": True})
    scenes = [Scene("boa noite", (step,)), Scene("boa noite longa", (step,))]
    assert resolve_scene("Boa Noite", scenes).name == "boa noite"
