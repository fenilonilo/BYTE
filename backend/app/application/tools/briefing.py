from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.briefing import Briefing


class DailyBriefing(Tool):
    spec = ToolSpec(
        name="daily_briefing",
        description=(
            "Resumo falado do dia: tempo, agenda, lembretes e tasks. Para 'bom dia' ou "
            "'como está meu dia'. Leia o texto como veio."
        ),
        parameters=object_schema({}),
        segment="agenda",
    )

    def __init__(self, briefing: Briefing) -> None:
        self._briefing = briefing

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return await self._briefing.compose()
