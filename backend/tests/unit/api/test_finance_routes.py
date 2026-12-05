from __future__ import annotations

from datetime import date

import pytest

from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_health import InMemoryHealth
from app.api import deps
from app.domain.exceptions import FinanceError, HealthUnavailableError
from app.domain.finance import Bill, CardStatus, MonthSummary
from app.domain.health import ExamHistory, ExamResult, Flag
from app.ports.health import HealthPort
from tests.unit.api.test_control import Panel

pytestmark = pytest.mark.unit
M = "?year=2026&month=10"


class CardsLedger(InMemoryExpenses):
    async def cards(self, year: int, month: int) -> tuple[CardStatus, ...]:
        return (CardStatus("Nubank", 120000, date(2026, 10, 10), 45.4),)


class DownLedger(InMemoryExpenses):
    async def summary(self, year: int, month: int) -> MonthSummary:
        raise FinanceError("x")


class DownHealth(HealthPort):
    async def summary(self) -> tuple[ExamResult, ...]:
        raise HealthUnavailableError("x")

    async def exam(self, name: str) -> ExamHistory:
        raise HealthUnavailableError("x")


def _panel() -> Panel:
    panel = Panel()
    panel.expenses.add_bill(Bill("b1", "Unimed", 38000, date(2026, 10, 12)))
    panel.expenses.add_bill(Bill("b2", "Internet", 9990, date(2026, 10, 8)))
    return panel


def _override(panel: Panel, dep: object, value: object) -> None:
    panel.client.app.dependency_overrides[dep] = lambda: value  # type: ignore[attr-defined]


def _exam(slug: str, value: float, flag: Flag) -> ExamHistory:
    result = ExamResult(slug, slug.title(), value, "mg/dL", None, 190, date(2026, 11, 3), flag)
    return ExamHistory(result)


def test_summary_and_bills_sorted_by_due_date() -> None:
    panel = _panel()
    summary = panel.get(f"/finance/summary{M}").json()
    assert summary["pending_count"] == 2
    assert summary["expense_cents"] == 47990
    bills = panel.get(f"/finance/bills{M}").json()["bills"]
    assert [b["id"] for b in bills] == ["b2", "b1"]


def test_pay_bill_asks_then_confirm_marks_paid() -> None:
    panel = _panel()
    asked = panel.send("POST", "/finance/bills/b1/pay").json()
    assert asked["status"] == "pending_confirmation"
    assert len(panel.get(f"/finance/bills{M}").json()["bills"]) == 2
    assert panel.send("POST", "/confirm", {"approve": True}).json()["status"] == "done"
    assert [b["id"] for b in panel.get(f"/finance/bills{M}").json()["bills"]] == ["b2"]


def test_pay_unknown_bill_is_404_and_pays_nothing() -> None:
    panel = _panel()
    assert panel.send("POST", "/finance/bills/zzz/pay").status_code == 404
    assert len(panel.get(f"/finance/bills{M}").json()["bills"]) == 2


def test_cards() -> None:
    panel = _panel()
    _override(panel, deps.get_expenses, CardsLedger())
    assert panel.get(f"/finance/cards{M}").json()["cards"] == [
        {"name": "Nubank", "invoice_cents": 120000, "due": "2026-10-10", "used_pct": 45.4}
    ]


def test_finance_failure_is_502() -> None:
    panel = _panel()
    _override(panel, deps.get_expenses, DownLedger())
    assert panel.get(f"/finance/summary{M}").status_code == 502


def test_health_alerts_list_only_out_of_range() -> None:
    panel = _panel()
    health = InMemoryHealth([_exam("ldl", 210, Flag.HIGH), _exam("hdl", 60, Flag.OK)])
    _override(panel, deps.get_health, health)
    items = panel.get("/health-exams/alerts").json()["items"]
    assert [(i["name"], i["flag"], i["value"]) for i in items] == [("Ldl", "alto", 210.0)]


def test_health_off_is_404_and_down_is_502() -> None:
    panel = _panel()
    _override(panel, deps.get_health, None)
    assert panel.get("/health-exams/alerts").status_code == 404
    _override(panel, deps.get_health, DownHealth())
    assert panel.get("/health-exams/alerts").status_code == 502
