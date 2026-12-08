from __future__ import annotations

from datetime import date

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_health import InMemoryHealth
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.tools.catalog import build_tool_registry
from app.application.tools.health import HealthAlerts, HealthExam
from app.domain.exceptions import HealthUnavailableError
from app.domain.health import ExamHistory, ExamResult, Flag
from app.ports.health import HealthPort

pytestmark = pytest.mark.unit


def res(
    slug: str, name: str, value: float, flag: Flag, *, lo: float | None, hi: float | None
) -> ExamResult:
    return ExamResult(slug, name, value, "mg/dL", lo, hi, date(2026, 11, 3), flag)


def health(*, extra_high: int = 0) -> InMemoryHealth:
    items = [
        ExamHistory(
            res("colesterol_total", "Colesterol total", 210, Flag.HIGH, lo=None, hi=190),
            (date(2026, 5, 2), 225),
        ),
        ExamHistory(res("tsh", "TSH", 2.5, Flag.OK, lo=0.4, hi=4.0)),
        ExamHistory(res("ferro", "Ferro", 40, Flag.LOW, lo=60, hi=150)),
        ExamHistory(res("ldl", "LDL", 100, Flag.NO_REFERENCE, lo=None, hi=None)),
    ]
    items += [
        ExamHistory(res(f"x{i}", f"X{i}", 9, Flag.HIGH, lo=None, hi=5)) for i in range(extra_high)
    ]
    return InMemoryHealth(items)


class Down(HealthPort):
    async def summary(self) -> tuple[ExamResult, ...]:
        raise HealthUnavailableError("x")

    async def exam(self, name: str) -> ExamHistory:
        raise HealthUnavailableError("x")


async def test_exam_with_trend() -> None:
    out = await HealthExam(health()).execute({"name": "colesterol"}, "k")
    assert out == (
        "Colesterol total: 210 mg/dL em 03/11/2026, acima da referência (até 190); "
        "antes 225 em 05/2026: caindo."
    )


async def test_exam_flags_and_decimals() -> None:
    tool = HealthExam(health())
    assert await tool.execute({"name": "tsh"}, "k") == (
        "TSH: 2,5 mg/dL em 03/11/2026, dentro da referência."
    )
    assert "abaixo da referência (mínimo 60)" in await tool.execute({"name": "ferro"}, "k")
    assert "sem referência" in await tool.execute({"name": "ldl"}, "k")


async def test_exam_unknown_and_down() -> None:
    assert await HealthExam(health()).execute({"name": "zinco"}, "k") == "Não encontrei esse exame."
    assert await HealthExam(Down()).execute({"name": "tsh"}, "k") == "Exames indisponíveis agora."


async def test_alerts() -> None:
    out = await HealthAlerts(health()).execute({}, "k")
    assert out.splitlines() == [
        "Colesterol total: 210 mg/dL, acima da referência (até 190)",
        "Ferro: 40 mg/dL, abaixo da referência (mínimo 60)",
    ]


async def test_alerts_capped_none_and_down() -> None:
    out = await HealthAlerts(health(extra_high=6)).execute({}, "k")
    assert len(out.splitlines()) == 7
    assert out.endswith("+2 outros.")
    empty = await HealthAlerts(InMemoryHealth()).execute({}, "k")
    assert empty == "Nenhum exame fora da referência."
    assert await HealthAlerts(Down()).execute({}, "k") == "Exames indisponíveis agora."


def test_registered_only_with_a_health_source() -> None:
    def names(source: HealthPort | None) -> set[str]:
        registry = build_tool_registry(
            InMemoryLight(),
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
            health=source,
        )
        return {t.spec.name for t in registry.values()}

    assert {"health_exam", "health_alerts"} <= names(InMemoryHealth())
    assert "health_exam" not in names(None)
