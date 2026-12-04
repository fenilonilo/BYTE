from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import FinanceError
from app.domain.finance import Bill, CategoryTotal, MonthSummary
from app.domain.world import Expense
from app.ports.expenses import ExpensesPort

if TYPE_CHECKING:
    from datetime import date

    from app.domain.finance import CardStatus

TOP_CATEGORIES = 3


class InMemoryExpenses(ExpensesPort):
    def __init__(self) -> None:
        self._rows: dict[str, Expense] = {}
        self._income: dict[str, tuple[int, date]] = {}
        self._bills: dict[str, Bill] = {}

    def add_bill(self, bill: Bill) -> None:
        """Seeds an unpaid bill: expenses added through the port are already paid."""
        self._bills[bill.id] = bill

    async def add_expense(
        self,
        key: str,
        amount_cents: int,
        category: str,
        description: str,
        day: date,
        *,
        payment_method: str | None = None,
    ) -> Expense:
        existing = self._rows.get(key)
        if existing is not None:
            return existing
        expense = Expense(
            key=key,
            amount_cents=amount_cents,
            category=category,
            description=description,
            day=day,
        )
        self._rows[key] = expense
        return expense

    def _month(self, year: int, month: int) -> list[Expense]:
        return [e for e in self._rows.values() if (e.day.year, e.day.month) == (year, month)]

    def _month_bills(self, year: int, month: int) -> list[Bill]:
        return [b for b in self._bills.values() if (b.due.year, b.due.month) == (year, month)]

    async def list_expenses(self, year: int, month: int) -> tuple[Expense, ...]:
        return tuple(sorted(self._month(year, month), key=lambda e: e.day))

    async def month_total(self, year: int, month: int) -> int:
        return sum(e.amount_cents for e in self._month(year, month))

    async def summary(self, year: int, month: int) -> MonthSummary:
        rows = self._month(year, month)
        by_category: dict[str, int] = {}
        for e in rows:
            by_category[e.category] = by_category.get(e.category, 0) + e.amount_cents
        top = sorted(by_category.items(), key=lambda kv: -kv[1])[:TOP_CATEGORIES]
        income = sum(c for c, d in self._income.values() if (d.year, d.month) == (year, month))
        bills = self._month_bills(year, month)
        expense = sum(e.amount_cents for e in rows) + sum(b.amount_cents for b in bills)
        return MonthSummary(
            income,
            expense,
            income - expense,
            len(bills),
            tuple(CategoryTotal(k, v) for k, v in top),
        )

    async def bills(self, year: int, month: int) -> tuple[Bill, ...]:
        return tuple(sorted(self._month_bills(year, month), key=lambda b: b.due))

    async def mark_paid(self, bill_id: str) -> None:
        if self._bills.pop(bill_id, None) is None:
            raise FinanceError(f"conta {bill_id} não encontrada")

    async def add_income(self, key: str, amount_cents: int, description: str, day: date) -> None:
        self._income.setdefault(key, (amount_cents, day))

    async def cards(self, year: int, month: int) -> tuple[CardStatus, ...]:
        return ()
