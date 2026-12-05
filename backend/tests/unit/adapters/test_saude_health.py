from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Self

import aiohttp
import pytest

from app.adapters.saude.saude_health import SaudeHealth, parse_analyte
from app.domain.exceptions import HealthUnavailableError, UnknownExamError
from app.domain.health import Flag, Trend

pytestmark = pytest.mark.unit

# Shape of GET /api/analitos in the Saúde app; values here are invented.
CHOL: dict[str, Any] = {
    "analito": "colesterol_total",
    "nome": "Colesterol total",
    "grupo": "Lipídios",
    "unidade": "mg/dL",
    "ultimo": {"data": "2026-11-03", "valor_num": 210.0, "status": "alto"},
    "anterior_valor": 225.0,
    "ref_min": None,
    "ref_max": 190.0,
    "serie": [["2025-01-10", 180.0], ["2026-05-02", 225.0], ["2026-11-03", 210.0]],
}
TSH: dict[str, Any] = {
    **CHOL,
    "analito": "tsh",
    "nome": "TSH",
    "ultimo": {"data": "2026-11-03", "valor_num": 2.0, "status": "ok"},
    "serie": [["2026-11-03", 2.0]],
}


def test_parse_analyte() -> None:
    h = parse_analyte(CHOL)
    assert h is not None
    assert (h.latest.value, h.latest.flag, h.latest.ref_max) == (210.0, Flag.HIGH, 190.0)
    assert h.previous == (date(2026, 5, 2), 225.0)
    assert h.trend is Trend.DOWN
    only = parse_analyte(TSH)
    assert only is not None
    assert only.previous is None


def test_analyte_without_value_is_skipped() -> None:
    raw = {**CHOL, "ultimo": {"data": "2026-11-03", "valor_num": None, "status": "sem_ref"}}
    assert parse_analyte(raw) is None


@dataclass
class FakeResponse:
    status: int
    body: Any = field(default_factory=list[Any])

    async def json(self) -> Any:
        return self.body

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


@dataclass
class FakeSession:
    reply: FakeResponse | Exception

    def get(self, url: str) -> FakeResponse:
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def make(monkeypatch: pytest.MonkeyPatch, reply: FakeResponse | Exception) -> SaudeHealth:
    health = SaudeHealth("http://saude:8100/", "pw")
    monkeypatch.setattr(health, "_http", lambda: FakeSession(reply))
    return health


async def test_summary_and_exam(monkeypatch: pytest.MonkeyPatch) -> None:
    health = make(monkeypatch, FakeResponse(200, [CHOL, TSH]))
    assert [r.slug for r in await health.summary()] == ["colesterol_total", "tsh"]
    assert (await health.exam("colesterol")).latest.value == 210.0
    with pytest.raises(UnknownExamError):
        await health.exam("zinco")


@pytest.mark.parametrize(
    "reply",
    [
        FakeResponse(401),
        FakeResponse(200, [{"analito": "x"}]),
        aiohttp.ClientConnectionError("down"),
        TimeoutError(),
    ],
)
async def test_failures_become_unavailable(
    monkeypatch: pytest.MonkeyPatch, reply: FakeResponse | Exception
) -> None:
    with pytest.raises(HealthUnavailableError):
        await make(monkeypatch, reply).summary()


async def test_session_is_built_once_and_closed() -> None:
    health = SaudeHealth("http://saude:8100/", "pw")
    await health.aclose()
    open_session = health._http  # pyright: ignore[reportPrivateUsage]
    session = open_session()
    assert open_session() is session
    await health.aclose()
    assert session.closed
