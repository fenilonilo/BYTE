from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.weekly_report import WeeklyReport


class WeeklyReportTool(Tool):
    spec = ToolSpec(
        name="weekly_report",
        description=(
            "Resumo falado da semana: tarefas, corridas, gastos e próxima semana. Para 'como "
            "foi minha semana?'. Leia o texto como veio."
        ),
        parameters=object_schema({}),
        segment="agenda",
    )

    def __init__(self, report: WeeklyReport) -> None:
        self._report = report

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return await self._report.compose()
