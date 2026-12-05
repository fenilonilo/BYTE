from __future__ import annotations

import pytest

from app.domain.diagnostics import Check, Status, problem_count, summarize

pytestmark = pytest.mark.unit


def _c(label: str, status: Status, reason: str = "") -> Check:
    return Check(label.lower(), label, "x", status, reason)


def test_all_ok_is_one_short_sentence() -> None:
    assert summarize((_c("Hue", "ok"),)) == "Tudo funcionando."


def test_problems_come_with_their_reason_and_off_ones_are_listed() -> None:
    checks = (
        _c("Notion", "error", "token recusado"),
        _c("Saúde", "degraded", "falta BYTE_SAUDE_PASSWORD"),
        _c("FinFlow", "off", "não configurado"),
    )
    assert summarize(checks) == (
        "Com problema: Notion — token recusado; Saúde — falta BYTE_SAUDE_PASSWORD."
        " Desligados: FinFlow."
    )
    assert problem_count(checks) == 2


def test_summary_is_capped_at_400_chars() -> None:
    checks = tuple(_c(f"Item{i}", "error", "x" * 40) for i in range(20))
    assert len(summarize(checks)) <= 400
