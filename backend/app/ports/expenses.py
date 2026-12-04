from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date

    from app.domain.finance import Bill, CardStatus, MonthSummary
    from app.domain.world import Expense


class ExpensesPort(ABC):
    """The owner's money: expenses, income, bills and cards. Amounts are cents."""

    @abstractmethod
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
        """Idempotent: the same `key` never writes a second row."""

    @abstractmethod
    async def list_expenses(self, year: int, month: int) -> tuple[Expense, ...]:
        """The month's rows, oldest first."""

    @abstractmethod
    async def month_total(self, year: int, month: int) -> int:
        """Total spent in cents."""

    @abstractmethod
    async def summary(self, year: int, month: int) -> MonthSummary:
        """Income, expense, balance, pending count and the biggest categories."""

    @abstractmethod
    async def bills(self, year: int, month: int) -> tuple[Bill, ...]:
        """The month's unpaid expenses, soonest due first."""

    @abstractmethod
    async def mark_paid(self, bill_id: str) -> None:
        """Raises `FinanceError` when the bill does not exist."""

    @abstractmethod
    async def add_income(self, key: str, amount_cents: int, description: str, day: date) -> None:
        """Idempotent on `key`."""

    @abstractmethod
    async def cards(self, year: int, month: int) -> tuple[CardStatus, ...]:
        """Invoice and limit use of each card for the month."""
