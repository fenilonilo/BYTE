from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import matches, object_schema, str_arg
from app.domain.exceptions import DomainError, ToolArgumentError
from app.domain.light import LightMode
from app.domain.scenes import SCENE_TOOLS, Scene, SceneStep
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from app.domain.climate import ClimateState
    from app.domain.light import LightState
    from app.ports.climate import ClimatePort
    from app.ports.light import LightPort
    from app.ports.logger import LoggerPort
    from app.ports.music import MusicPort
    from app.ports.scenes import ScenesPort

UNAVAILABLE = "indisponível"


def resolve_scene(query: str, scenes: Sequence[Scene]) -> Scene:
    """An exact name wins over a loose match; no single match -> error listing the names."""
    hits = [s for s in scenes if matches(query, s.name)]
    exact = [s for s in hits if matches(s.name, query)]
    if len(exact) == 1 or len(hits) == 1:
        return (exact or hits)[0]
    raise ToolArgumentError("cena desconhecida ou ambígua; cenas: " + _names(scenes))


def _names(scenes: Sequence[Scene]) -> str:
    return "; ".join(s.name for s in scenes) or "nenhuma"


class ListScenes(Tool):
    spec = ToolSpec(
        name="list_scenes",
        description="Lista os nomes das cenas salvas (ex.: boa noite, modo cinema).",
        parameters=object_schema({}),
        segment="home",
    )

    def __init__(self, scenes: ScenesPort) -> None:
        self._scenes = scenes

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return _names(await self._scenes.all())


class RunScene(Tool):
    spec = ToolSpec(
        name="run_scene",
        description="Executa uma cena (várias ações da casa de uma vez), pelo nome.",
        parameters=object_schema({"name": ("string", "Nome da cena, como em list_scenes.")}),
        segment="home",
    )

    def __init__(
        self,
        scenes: ScenesPort,
        lookup: Callable[[str], Tool],
        log: LoggerPort,
        timeout: float,
    ) -> None:
        self._scenes = scenes
        self._lookup = lookup
        self._log = log
        self._timeout = timeout

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        scene = resolve_scene(str_arg(args, "name"), await self._scenes.all())
        steps = [s for s in scene.steps if self._runnable(s)]
        results = await asyncio.gather(
            *(self._step(s, f"{key}:{i}") for i, s in enumerate(steps)), return_exceptions=False
        )
        failed = [s.tool for s, ok in zip(steps, results, strict=True) if not ok]
        text = f"cena {scene.name}: {len(steps) - len(failed)} ok"
        return f"{text}, falhou: {', '.join(failed)}" if failed else text

    def _runnable(self, step: SceneStep) -> bool:
        try:
            ok = step.tool in SCENE_TOOLS and not self._lookup(step.tool).needs_confirmation(
                step.args
            )
        except DomainError:
            ok = False
        if not ok:
            self._log.warning("scene.step_skipped", tool=step.tool)
        return ok

    async def _step(self, step: SceneStep, key: str) -> bool:
        try:
            await asyncio.wait_for(
                self._lookup(step.tool).execute(step.args, key), timeout=self._timeout
            )
        except (DomainError, TimeoutError) as exc:
            self._log.warning("scene.step_failed", tool=step.tool, error=type(exc).__name__)
            return False
        return True


def _light_args(name: str, state: LightState) -> dict[str, object]:
    if not state.power:
        return {"name": name, "power": False}
    if state.mode is LightMode.COLOUR:
        c = state.color
        return {
            "name": name,
            "power": True,
            "hue": c.hue,
            "saturation": c.saturation,
            "brightness": c.brightness,
        }
    return {
        "name": name,
        "power": True,
        "brightness": state.brightness,
        "color_temperature": state.color_temperature,
    }


def _climate_args(name: str, state: ClimateState) -> dict[str, object]:
    if not state.power:
        return {"name": name, "power": False}
    return {
        "name": name,
        "power": True,
        "mode": state.mode.value,
        "target_temperature": state.target_temperature,
    }


class SaveScene(Tool):
    spec = ToolSpec(
        name="save_scene",
        description=(
            "Salva o estado atual das luzes e dos ar-condicionados como uma cena com esse nome "
            "(sobrescreve a de mesmo nome)."
        ),
        parameters=object_schema({"name": ("string", "Nome da nova cena.")}),
        segment="home",
    )

    def __init__(self, scenes: ScenesPort, light: LightPort, climate: ClimatePort) -> None:
        self._scenes = scenes
        self._light = light
        self._climate = climate

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        name = str_arg(args, "name")
        for old in await self._scenes.all():
            if matches(old.name, name) and matches(name, old.name):
                name = old.name  # same name, other accents or case: overwrite it
        steps = (*await self._light_steps(), *await self._climate_steps())
        await self._scenes.put(Scene(name, steps))
        return f"cena {name} salva: {len(steps)} passos"

    async def _light_steps(self) -> list[SceneStep]:
        steps: list[SceneStep] = []
        for name in await self._light.devices():
            try:
                steps.append(
                    SceneStep("set_light", _light_args(name, await self._light.get_state(name)))
                )
            except DomainError:
                continue  # an unreachable lamp has no state to save
        return steps

    async def _climate_steps(self) -> list[SceneStep]:
        steps: list[SceneStep] = []
        for name in await self._climate.devices():
            try:
                state = await self._climate.get_state(name)
                steps.append(SceneStep("set_climate", _climate_args(name, state)))
            except DomainError:
                continue
        return steps


class DeleteScene(Tool):
    spec = ToolSpec(
        name="delete_scene",
        description="Apaga uma cena salva, pelo nome.",
        parameters=object_schema({"name": ("string", "Nome da cena, como em list_scenes.")}),
        segment="home",
        requires_confirmation=True,
    )

    def __init__(self, scenes: ScenesPort) -> None:
        self._scenes = scenes

    def summarize(self, args: Mapping[str, object]) -> str:
        return f"Apagar a cena {str_arg(args, 'name')}"

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        scene = resolve_scene(str_arg(args, "name"), await self._scenes.all())
        await self._scenes.remove(scene.name)
        return f"cena {scene.name} apagada"


class HomeStatus(Tool):
    spec = ToolSpec(
        name="home_status",
        description="Resumo de uma linha: todas as luzes, ar-condicionados e a música.",
        parameters=object_schema({}),
        segment="home",
    )

    def __init__(self, light: LightPort, climate: ClimatePort, music: MusicPort) -> None:
        self._light = light
        self._climate = climate
        self._music = music

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        parts = await asyncio.gather(self._lights(), self._climates(), self._playing())
        return "; ".join(p for group in parts for p in group)

    async def _lights(self) -> list[str]:
        try:
            names = await self._light.devices()
        except DomainError:
            return [f"luzes: {UNAVAILABLE}"]
        return list(await asyncio.gather(*(self._one_light(n) for n in names)))

    async def _one_light(self, name: str) -> str:
        try:
            s = await self._light.get_state(name)
        except DomainError:
            return f"{name}: {UNAVAILABLE}"
        return f"{name}: {f'ligada {s.brightness}%' if s.power else 'desligada'}"

    async def _climates(self) -> list[str]:
        try:
            names = await self._climate.devices()
        except DomainError:
            return [f"ar: {UNAVAILABLE}"]
        return list(await asyncio.gather(*(self._one_climate(n) for n in names)))

    async def _one_climate(self, name: str) -> str:
        try:
            s = await self._climate.get_state(name)
        except DomainError:
            return f"{name}: {UNAVAILABLE}"
        if not s.power:
            return f"{name}: desligado"
        return f"{name}: {s.mode.value} {s.target_temperature:g}°C ({s.current_temperature:g})"

    async def _playing(self) -> list[str]:
        try:
            s = await self._music.state()
        except DomainError:
            return [f"música: {UNAVAILABLE}"]
        what = "" if s.item is None else f" {s.item.name}"
        return [f"música: {'tocando' if s.playing else 'parada'}{what}"]
