from __future__ import annotations

from datetime import date

import pytest

from app.domain.exceptions import UnknownExamError
from app.domain.health import ExamHistory, ExamResult, Flag, Trend, find_exam

pytestmark = pytest.mark.unit


def result(slug: str, name: str, value: float = 10.0) -> ExamResult:
    return ExamResult(slug, name, value, "u", None, 20.0, date(2026, 11, 3), Flag.OK)


HISTORIES = [
    ExamHistory(result("colesterol_total", "Colesterol total")),
    ExamHistory(result("ldl", "LDL")),
    ExamHistory(result("glicose_jejum", "Glicose em jejum")),
    ExamHistory(result("triglicerides", "Triglicérides")),
    ExamHistory(result("bilirrubina_total", "Bilirrubina total")),
    ExamHistory(result("bilirrubina_direta", "Bilirrubina direta")),
]


@pytest.mark.parametrize(
    ("query", "slug"),
    [
        ("Colesterol", "colesterol_total"),
        ("glicose", "glicose_jejum"),
        ("TRIGLICERÍDEOS", "triglicerides"),
        ("triglicerides", "triglicerides"),
        ("ldl", "ldl"),
        ("Glicose em jejum", "glicose_jejum"),
        ("jejum", "glicose_jejum"),
    ],
)
def test_find_exam(query: str, slug: str) -> None:
    assert find_exam(query, HISTORIES).latest.slug == slug


def test_ambiguous_name_lists_options() -> None:
    with pytest.raises(UnknownExamError, match="Bilirrubina direta"):
        find_exam("bilirrubina", HISTORIES)


def test_unknown_name() -> None:
    with pytest.raises(UnknownExamError):
        find_exam("zinco", HISTORIES)
    with pytest.raises(UnknownExamError):
        find_exam("  ", HISTORIES)


@pytest.mark.parametrize(
    ("now", "before", "trend"),
    [(12.0, 10.0, Trend.UP), (8.0, 10.0, Trend.DOWN), (10.1, 10.0, Trend.STABLE)],
)
def test_trend(now: float, before: float, trend: Trend) -> None:
    h = ExamHistory(result("x", "X", now), (date(2026, 5, 1), before))
    assert h.trend is trend
    assert ExamHistory(result("x", "X")).trend is None
