from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.diagnostics import CheckSpec, Diagnostics, ProbeResult
from app.application.tools.catalog import build_tool_registry
from app.application.tools.diagnostics import DiagnosticsTool
from tests.fakes.clock import FakeClock

pytestmark = pytest.mark.unit


async def _bad() -> ProbeResult:
    return "error", "token recusado"


async def _ok() -> ProbeResult:
    return "ok", ""


def _diag(*specs: CheckSpec) -> Diagnostics:
    return Diagnostics(
        specs,
        config_issues=(),
        runtime_issues=list,
        clock=lambda: datetime(2026, 12, 4, tzinfo=UTC),
        monotonic=FakeClock(),
    )


async def test_everything_fine() -> None:
    tool = DiagnosticsTool(_diag(CheckSpec("a", "A", "x", "", _ok)))
    assert await tool.execute({}, "k") == "Tudo funcionando."


async def test_problems_and_switched_off_features_are_named() -> None:
    tool = DiagnosticsTool(
        _diag(
            CheckSpec("n", "Notion", "x", "", _bad),
            CheckSpec("f", "FinFlow", "x", "", None),
        )
    )
    assert await tool.execute({}, "k") == (
        "Com problema: Notion — token recusado. Desligados: FinFlow."
    )


def test_tool_is_registered_only_with_a_diagnostics_service() -> None:
    def names(diagnostics: Diagnostics | None) -> set[str]:
        registry = build_tool_registry(
            InMemoryLight(),
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
            diagnostics=diagnostics,
        )
        return {t.spec.name for t in registry.values()}

    assert "diagnostics" in names(_diag())
    assert "diagnostics" not in names(None)
