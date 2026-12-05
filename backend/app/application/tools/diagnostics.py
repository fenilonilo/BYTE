from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema
from app.domain.diagnostics import summarize
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.diagnostics import Diagnostics


class DiagnosticsTool(Tool):
    spec = ToolSpec(
        name="diagnostics",
        description="Diagnóstico do Byte: o que está fora do ar, sem credencial ou desligado.",
        parameters=object_schema({}),
        segment="home",
    )

    def __init__(self, diagnostics: Diagnostics) -> None:
        self._diagnostics = diagnostics

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return summarize((await self._diagnostics.run()).checks)
