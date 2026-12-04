from __future__ import annotations

from datetime import date

import pytest

from app.adapters.finflow.finflow_finance import FinFlowFinance
from app.domain.exceptions import FinanceError

pytestmark = pytest.mark.unit

CATEGORIES = [{"id": 1, "name": "Mercado"}, {"id": 2, "name": "Saúde"}]
METHODS = [
    {"id": 1, "name": "Pix", "card_function": None},
    {"id": 2, "name": "Nubank", "card_function": "credit"},
]
TX = [
    {
        "id": 7,
        "date": "2026-12-12",
        "description": "Unimed",
        "amount": "380.00",
        "type": "expense",
        "category": "Saúde",
        "is_paid": False,
    },
    {
        "id": 3,
        "date": "2026-12-02",
        "description": "Feira",
        "amount": "52.30",
        "type": "expense",
        "category": "Mercado",
        "is_paid": True,
    },
    {
        "id": 9,
        "date": "2026-12-05",
        "description": "Internet",
        "amount": "99.90",
        "type": "expense",
        "category": None,
        "is_paid": False,
    },
]
SUMMARY = {
    "income": "5000.00",
    "expense": "3200.50",
    "balance": "1799.50",
    "pending_count": 2,
    "by_category": [
        {"category": "Lazer", "total": "100.00"},
        {"category": "Mercado", "total": "800.00"},
        {"category": "Saúde", "total": "380.00"},
        {"category": "Casa", "total": "50.00"},
    ],
}
CARDS = [
    {
        "card": "Nubank",
        "committed_pct": "45.5",
        "invoice": {"amount": "1200.00", "due_date": "2026-12-10"},
    },
    {
        "card": "Itaú",
        "committed_pct": None,
        "invoice": {"amount": "0.00", "due_date": "2026-12-15"},
    },
]


class FakeFinFlow:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.replies: dict[str, object] = {
            "list_categories": CATEGORIES,
            "list_payment_methods": METHODS,
            "list_transactions": TX,
            "month_summary": SUMMARY,
            "card_invoices": CARDS,
            "add_transaction": {"created": True},
            "update_transaction": {"id": 7},
        }
        self.failure: Exception | None = None

    async def __call__(self, tool: str, args: dict[str, object]) -> object:
        self.calls.append((tool, args))
        if self.failure is not None:
            raise self.failure
        return self.replies[tool]

    def sent(self, tool: str) -> list[dict[str, object]]:
        return [a for t, a in self.calls if t == tool]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def server() -> FakeFinFlow:
    return FakeFinFlow()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def finance(server: FakeFinFlow, clock: Clock) -> FinFlowFinance:
    return FinFlowFinance(server, clock)


async def test_add_expense_sends_names_a_decimal_and_the_idempotency_key(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    expense = await finance.add_expense("k1", 5230, "mercado", "feira", date(2026, 12, 2))
    assert server.sent("add_transaction") == [
        {
            "type": "expense",
            "description": "feira",
            "amount": "52.30",
            "date": "2026-12-02",
            "category": "Mercado",
            "is_paid": True,
            "key": "k1",
        }
    ]
    assert (expense.category, expense.amount_cents) == ("Mercado", 5230)


async def test_a_credit_card_purchase_is_left_unpaid(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    await finance.add_expense("k", 1000, "Mercado", "x", date(2026, 12, 2), payment_method="nubank")
    sent = server.sent("add_transaction")[0]
    assert (sent["payment_method"], sent["is_paid"]) == ("Nubank", False)
    await finance.add_expense("k2", 1000, "Mercado", "x", date(2026, 12, 2), payment_method="pix")
    assert server.sent("add_transaction")[1]["is_paid"] is True


async def test_an_unknown_category_lists_the_valid_ones_and_writes_nothing(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    with pytest.raises(FinanceError, match="Mercado, Saúde"):
        await finance.add_expense("k", 1000, "viagem", "x", date(2026, 12, 2))
    assert server.sent("add_transaction") == []


async def test_an_unknown_payment_method_lists_the_valid_ones(
    finance: FinFlowFinance,
) -> None:
    with pytest.raises(FinanceError, match="Pix, Nubank"):
        await finance.add_expense("k", 1, "Mercado", "x", date(2026, 12, 2), payment_method="vr")


async def test_names_are_cached_for_an_hour(
    finance: FinFlowFinance, server: FakeFinFlow, clock: Clock
) -> None:
    await finance.add_expense("a", 1, "Mercado", "x", date(2026, 12, 2))
    await finance.add_expense("b", 1, "Saúde", "x", date(2026, 12, 2))
    assert len(server.sent("list_categories")) == 1
    clock.now = 3601.0
    await finance.add_expense("c", 1, "Saúde", "x", date(2026, 12, 2))
    assert len(server.sent("list_categories")) == 2


async def test_list_expenses_converts_to_cents(finance: FinFlowFinance) -> None:
    rows = await finance.list_expenses(2026, 12)
    assert [(r.description, r.amount_cents, r.day) for r in rows][1] == (
        "Feira",
        5230,
        date(2026, 12, 2),
    )
    assert rows[2].category == ""


async def test_month_total_is_the_summary_expense(finance: FinFlowFinance) -> None:
    assert await finance.month_total(2026, 12) == 320050


async def test_summary_keeps_the_three_biggest_categories(finance: FinFlowFinance) -> None:
    s = await finance.summary(2026, 12)
    assert (s.income_cents, s.balance_cents, s.pending_count) == (500000, 179950, 2)
    assert [(c.category, c.cents) for c in s.top] == [
        ("Mercado", 80000),
        ("Saúde", 38000),
        ("Lazer", 10000),
    ]


async def test_bills_are_the_unpaid_expenses_by_due_date(finance: FinFlowFinance) -> None:
    bills = await finance.bills(2026, 12)
    assert [(b.id, b.description, b.amount_cents) for b in bills] == [
        ("9", "Internet", 9990),
        ("7", "Unimed", 38000),
    ]


async def test_mark_paid_updates_the_transaction(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    await finance.mark_paid("7")
    assert server.sent("update_transaction") == [{"id": 7, "is_paid": True}]


async def test_mark_paid_refuses_an_id_that_is_not_a_number(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    with pytest.raises(FinanceError):
        await finance.mark_paid("unimed")
    assert server.sent("update_transaction") == []


async def test_add_income_is_paid_and_keyed(finance: FinFlowFinance, server: FakeFinFlow) -> None:
    await finance.add_income("pay", 300000, "salário", date(2026, 12, 5))
    assert server.sent("add_transaction") == [
        {
            "type": "income",
            "description": "salário",
            "amount": "3000.00",
            "date": "2026-12-05",
            "is_paid": True,
            "key": "pay",
        }
    ]


async def test_cards_report_invoice_due_date_and_limit_use(finance: FinFlowFinance) -> None:
    cards = await finance.cards(2026, 12)
    assert (cards[0].name, cards[0].invoice_cents, cards[0].due, cards[0].used_pct) == (
        "Nubank",
        120000,
        date(2026, 12, 10),
        45.5,
    )
    assert cards[1].used_pct is None


@pytest.mark.parametrize("method", ["summary", "bills", "cards", "list_expenses"])
async def test_a_malformed_reply_becomes_a_finance_error(
    finance: FinFlowFinance, server: FakeFinFlow, method: str
) -> None:
    for tool in ("month_summary", "list_transactions", "card_invoices"):
        server.replies[tool] = "oops"
    with pytest.raises(FinanceError):
        await getattr(finance, method)(2026, 12)


@pytest.mark.parametrize(
    "bad",
    [
        {"amount": "abc"},
        {"date": "12/12"},
        {"description": 5},
    ],
)
async def test_a_malformed_row_becomes_a_finance_error(
    finance: FinFlowFinance, server: FakeFinFlow, bad: dict[str, object]
) -> None:
    server.replies["list_transactions"] = [{**TX[0], **bad}]
    with pytest.raises(FinanceError):
        await finance.bills(2026, 12)


async def test_a_bad_percentage_becomes_a_finance_error(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    server.replies["card_invoices"] = [{**CARDS[0], "committed_pct": "lots"}]
    with pytest.raises(FinanceError):
        await finance.cards(2026, 12)


async def test_a_client_failure_passes_through(
    finance: FinFlowFinance, server: FakeFinFlow
) -> None:
    server.failure = FinanceError("finflow TimeoutError")
    with pytest.raises(FinanceError, match="Timeout"):
        await finance.month_total(2026, 12)
