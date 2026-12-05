from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema, str_arg
from app.domain.exceptions import HealthUnavailableError, UnknownExamError
from app.domain.health import Flag
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.domain.health import ExamResult
    from app.ports.health import HealthPort

SEGMENT = "health"
MAX_ALERTS = 6
UNAVAILABLE = "Exames indisponíveis agora."


def _num(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def _range(r: ExamResult) -> str:
    if r.flag is Flag.HIGH and r.ref_max is not None:
        return f"acima da referência (até {_num(r.ref_max)})"
    if r.flag is Flag.LOW and r.ref_min is not None:
        return f"abaixo da referência (mínimo {_num(r.ref_min)})"
    return "dentro da referência" if r.flag is Flag.OK else "sem referência"


class HealthExam(Tool):
    spec = ToolSpec(
        name="health_exam",
        description=(
            "Resultado mais recente de um exame de sangue do dono (colesterol, glicose, TSH, "
            "vitamina D...) e como mudou desde o anterior. Só leitura."
        ),
        parameters=object_schema({"name": ("string", "Nome do exame.")}),
        segment=SEGMENT,
    )

    def __init__(self, health: HealthPort) -> None:
        self._health = health

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        name = str_arg(args, "name")
        try:
            h = await self._health.exam(name)
        except UnknownExamError as exc:
            return str(exc)
        except HealthUnavailableError:
            return UNAVAILABLE
        r = h.latest
        text = f"{r.name}: {_num(r.value)} {r.unit} em {r.day:%d/%m/%Y}, {_range(r)}"
        if h.previous is not None and (trend := h.trend):
            day, value = h.previous
            text += f"; antes {_num(value)} em {day:%m/%Y}: {trend}"
        return text + "."


class HealthAlerts(Tool):
    spec = ToolSpec(
        name="health_alerts",
        description="Exames do dono fora da faixa de referência no resultado mais recente.",
        parameters=object_schema({}),
        segment=SEGMENT,
    )

    def __init__(self, health: HealthPort) -> None:
        self._health = health

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        try:
            results = await self._health.summary()
        except HealthUnavailableError:
            return UNAVAILABLE
        out = [r for r in results if r.out_of_range]
        if not out:
            return "Nenhum exame fora da referência."
        lines = [f"{r.name}: {_num(r.value)} {r.unit}, {_range(r)}" for r in out[:MAX_ALERTS]]
        extra = len(out) - MAX_ALERTS
        return "\n".join(lines) + (f"\n+{extra} outros." if extra > 0 else "")
