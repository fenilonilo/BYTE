from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.application.tools.finance import (
    AddExpense,
    AddIncome,
    CardStatusTool,
    FinanceSummary,
    MonthTotal,
    PayBill,
    PendingBills,
)
from app.domain.briefing import bills_line
from app.domain.exceptions import ToolArgumentError
from app.domain.finance import Bill, CardStatus, reais_words

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.application.tool import Tool

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


def CLOCK() -> datetime:  # noqa: N802 - reads as a constant at the call sites
    return NOW


class CardsLedger(InMemoryExpenses):
    async def cards(self, year: int, month: int) -> tuple[CardStatus, ...]:
        return (
            CardStatus("Nubank", 120000, date(2026, 12, 10), 45.4),
            CardStatus("Itaú", 0, None, None),
        )


@pytest.fixture
def ledger() -> InMemoryExpenses:
    ledger = InMemoryExpenses()
    ledger.add_bill(Bill("7", "Unimed", 38000, date(2026, 12, 12)))
    ledger.add_bill(Bill("8", "Internet", 9990, date(2026, 12, 5)))
    ledger.add_bill(Bill("9", "Unimed odonto", 4500, date(2026, 12, 20)))
    ledger.add_bill(Bill("10", "Aluguel", 100000, date(2027, 1, 5)))
    return ledger


async def test_summary_reads_like_a_sentence(ledger: InMemoryExpenses) -> None:
    await ledger.add_expense("a", 80000, "Mercado", "feira", date(2026, 12, 2))
    await ledger.add_income("pay", 500000, "salário", date(2026, 12, 5))
    text = await FinanceSummary(ledger, CLOCK).execute({}, "k")
    assert text.startswith("Dezembro: entrou R$ 5000,00, saiu R$ 1")
    assert "maiores: Mercado R$ 800,00" in text
    assert text.endswith("3 contas pendentes.")


async def test_summary_of_another_month_and_a_bad_month(ledger: InMemoryExpenses) -> None:
    tool = FinanceSummary(ledger, CLOCK)
    assert (await tool.execute({"month": 1}, "k")).startswith("Janeiro: entrou R$ 0,00")
    with pytest.raises(ToolArgumentError):
        await tool.execute({"month": 13}, "k")


async def test_a_later_month_is_last_years(ledger: InMemoryExpenses) -> None:
    await ledger.add_expense("d", 5000, "Mercado", "feira", date(2026, 12, 2))
    tool = FinanceSummary(ledger, lambda: datetime(2027, 1, 10, tzinfo=UTC))
    assert "maiores: Mercado R$ 50,00" in await tool.execute({"month": 12}, "k")


async def test_pending_bills_are_sorted_by_due_date(ledger: InMemoryExpenses) -> None:
    text = await PendingBills(ledger, CLOCK).execute({}, "k")
    assert text == "Internet R$ 99,90 dia 5; Unimed R$ 380,00 dia 12; Unimed odonto R$ 45,00 dia 20"


async def test_no_pending_bills(ledger: InMemoryExpenses) -> None:
    assert "Nenhuma" in await PendingBills(InMemoryExpenses(), CLOCK).execute({}, "k")


async def test_pay_bill_marks_the_match_paid(ledger: InMemoryExpenses) -> None:
    text = await PayBill(ledger, CLOCK).execute({"description": "internet"}, "k")
    assert text == "Conta paga: Internet, R$ 99,90"
    assert [b.id for b in await ledger.bills(2026, 12)] == ["7", "9"]


async def test_pay_bill_with_two_matches_lists_them_and_pays_nothing(
    ledger: InMemoryExpenses,
) -> None:
    text = await PayBill(ledger, CLOCK).execute({"description": "unimed"}, "k")
    assert "Mais de uma conta" in text
    assert "Unimed R$ 380,00" in text
    assert len(await ledger.bills(2026, 12)) == 3


async def test_pay_bill_with_no_match(ledger: InMemoryExpenses) -> None:
    assert "Nenhuma conta" in await PayBill(ledger, CLOCK).execute({"description": "luz"}, "k")


async def test_money_writes_ask_and_say_what_they_will_do(ledger: InMemoryExpenses) -> None:
    pay = PayBill(ledger, CLOCK)
    income = AddIncome(ledger, CLOCK)
    assert pay.needs_confirmation({"description": "Unimed"})
    assert income.needs_confirmation({"amount_cents": 1, "description": "x"})
    assert pay.summarize({"description": "Unimed"}) == "Marcar como paga a conta Unimed"
    assert income.summarize({"amount_cents": 300000, "description": "salário"}) == (
        "Registrar entrada de R$ 3000,00: salário"
    )


async def test_add_income_defaults_to_today_and_is_idempotent(ledger: InMemoryExpenses) -> None:
    tool = AddIncome(ledger, CLOCK)
    args = {"amount_cents": 300000, "description": "salário"}
    assert await tool.execute(args, "same") == "Entrada registrada: R$ 3000,00"
    await tool.execute(args, "same")
    assert (await ledger.summary(2026, 12)).income_cents == 300000
    await tool.execute({**args, "date": "2026-11-05"}, "other")
    assert (await ledger.summary(2026, 11)).income_cents == 300000


@pytest.mark.parametrize("amount", [0, -5, True, "10"])
async def test_add_income_rejects_a_bad_amount(ledger: InMemoryExpenses, amount: object) -> None:
    with pytest.raises(ToolArgumentError):
        await AddIncome(ledger, CLOCK).execute({"amount_cents": amount, "description": "x"}, "k")


async def test_add_expense_takes_an_optional_payment_method(ledger: InMemoryExpenses) -> None:
    tool = AddExpense(ledger)
    base = {
        "amount_cents": 5000,
        "category": "mercado",
        "description": "feira",
        "date": "2026-12-02",
    }
    assert await tool.execute({**base, "payment_method": None}, "k") == (
        "Gasto registrado: R$ 50,00 em mercado"
    )
    assert "payment_method" not in tool.spec.parameters["required"]  # type: ignore[operator]


async def test_month_total_checks_the_month(ledger: InMemoryExpenses) -> None:
    with pytest.raises(ToolArgumentError):
        await MonthTotal(ledger).execute({"year": 2026, "month": 0}, "k")


async def test_card_status_lists_invoice_due_day_and_limit() -> None:
    text = await CardStatusTool(CardsLedger(), CLOCK).execute({}, "k")
    assert text == "Nubank: fatura R$ 1200,00 vence dia 10, 45% do limite; Itaú: fatura R$ 0,00"
    assert "Nenhum cartão" in await CardStatusTool(InMemoryExpenses(), CLOCK).execute({}, "k")


def test_tools_are_in_the_finance_segment() -> None:
    tools: Sequence[Tool] = (
        PendingBills(InMemoryExpenses(), CLOCK),
        CardStatusTool(InMemoryExpenses(), CLOCK),
    )
    assert {t.spec.segment for t in tools} == {"finance"}


def test_reais_are_spoken_in_words() -> None:
    assert reais_words(38000) == "380 reais"
    assert reais_words(100) == "1 real"
    assert reais_words(1250) == "12 reais e 50 centavos"


def test_the_briefing_line_covers_today_through_three_days_ahead() -> None:
    bills = [
        Bill("1", "Unimed", 38000, date(2026, 12, 12)),
        Bill("2", "Luz", 15050, date(2026, 12, 4)),
        Bill("3", "Internet", 9990, date(2026, 12, 7)),
        Bill("4", "Velha", 100, date(2026, 12, 3)),
    ]
    assert bills_line(bills, date(2026, 12, 4)) == (
        "Contas a vencer: Luz, 150 reais e 50 centavos, dia 4; "
        "Internet, 99 reais e 90 centavos, dia 7."
    )
    assert bills_line(bills, date(2026, 12, 20)) is None


async def test_pay_bill_by_id_refuses_an_id_outside_the_unpaid_list(
    ledger: InMemoryExpenses,
) -> None:
    with pytest.raises(ToolArgumentError):
        await PayBill(ledger, CLOCK).execute({"bill_id": "nope", "description": "x"}, "k")
