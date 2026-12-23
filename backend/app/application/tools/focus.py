from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema, opt_int, same
from app.domain.exceptions import ToolArgumentError
from app.domain.reminders import spoken_time
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.focus import Focus
    from app.ports.scenes import ScenesPort

MAX_MINUTES = 180
SCENE = "foco"


class SetFocus(Tool):
    spec = ToolSpec(
        name="focus",
        description="Modo foco: segura seus avisos por N minutos (0 encerra).",
        parameters=object_schema({"minutes": ("integer", "Minutos, 1 a 180; 0 encerra.")}),
        segment="agenda",
    )

    def __init__(self, focus: Focus, scenes: tuple[ScenesPort, Tool, float] | None = None) -> None:
        """`scenes` is the store, `run_scene` and how long the scene may take."""
        self._focus = focus
        self._scenes = scenes

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        minutes = opt_int(args, "minutes")
        if minutes is None or not 0 <= minutes <= MAX_MINUTES:
            raise ToolArgumentError(f"minutes deve ser de 0 a {MAX_MINUTES}")
        if minutes == 0:
            return "Foco encerrado." if await self._focus.stop() else "Não há foco ativo."
        until = await self._focus.start(minutes)
        return f"Foco até {spoken_time(until)}.{await self._scene(key)}"

    async def _scene(self, key: str) -> str:
        """What to add to the answer: nothing unless the scene exists and went wrong."""
        if self._scenes is None:
            return ""
        scenes, run, timeout = self._scenes
        try:
            name = next((s.name for s in await scenes.all() if same(s.name, SCENE)), None)
            if name is None:
                return ""
            output = await asyncio.wait_for(run.execute({"name": name}, f"{key}:scene"), timeout)
        except TimeoutError:
            return " Não sei se a cena foco rodou."
        except Exception:
            return " A cena foco não rodou."
        return " A cena foco não rodou por inteiro." if "falhou:" in output else ""
