from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.anything import AnythingToKnow


class AnythingToKnowTool(Tool):
    spec = ToolSpec(
        name="anything_to_know",
        description="O que o dono precisa saber agora ou perdeu; leia o texto como veio.",
        parameters=object_schema({}),
        segment="agenda",
    )

    def __init__(self, anything: AnythingToKnow) -> None:
        self._anything = anything

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return await self._anything.compose()
