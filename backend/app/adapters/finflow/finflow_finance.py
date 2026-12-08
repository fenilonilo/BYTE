from __future__ import annotations

import time
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, cast

from app.domain.exceptions import FinanceError
from app.domain.finance import Bill, CardStatus, CategoryTotal, MonthSummary
from app.domain.world import Expense
from app.ports.expenses import ExpensesPort

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    Caller = Callable[[str, dict[str, object]], Awaitable[object]]

Row = dict[str, object]

CACHE_SECONDS = 3600.0
TOP_CATEGORIES = 3
CREDIT = "credit"


def _bad() -> FinanceError:
    return FinanceError("resposta inesperada do finflow")


def _rows(value: object) -> list[Row]:
    if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
        raise _bad()
    return cast("list[Row]", value)


def _row(value: object) -> Row:
    if not isinstance(value, dict):
        raise _bad()
    return cast("Row", value)


def _text(row: Row, key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str):
        raise _bad()
    return value


def _opt_text(row: Row, key: str) -> str | None:
    value = row.get(key)
    return value if isinstance(value, str) else None


def _cents(row: Row, key: str) -> int:
    try:
        return int((Decimal(_text(row, key)) * 100).to_integral_value())
    except ArithmeticError as exc:
        raise _bad() from exc


def _pct(value: str | None) -> float | None:
    try:
        return None if value is None else float(value)
    except ValueError as exc:
        raise _bad() from exc


def _money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _day(row: Row, key: str) -> date:
    try:
        return date.fromisoformat(_text(row, key))
    except ValueError as exc:
        raise _bad() from exc


class FinFlowFinance(ExpensesPort):
    """Money through FinFlow's MCP tools. FinFlow keeps the truth; only the names of
    categories and payment methods are cached, for an hour."""

    def __init__(self, call: Caller, clock: Callable[[], float] = time.monotonic) -> None:
        self._call = call
        self._clock = clock
        self._names: dict[str, tuple[float, list[Row]]] = {}

    async def _lookup(self, tool: str) -> list[Row]:
        cached = self._names.get(tool)
        if cached is not None and self._clock() - cached[0] < CACHE_SECONDS:
            return cached[1]
        rows = _rows(await self._call(tool, {}))
        self._names[tool] = (self._clock(), rows)
        return rows

    async def _resolve(self, tool: str, label: str, name: str) -> Row:
        rows = await self._lookup(tool)
        for row in rows:
            if _text(row, "name").casefold() == name.strip().casefold():
                return row
        options = ", ".join(_text(r, "name") for r in rows)
        raise FinanceError(f"{label} '{name}' não existe. Opções: {options}.")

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
        cat = _text(await self._resolve("list_categories", "Categoria", category), "name")
        args: dict[str, object] = {
            "type": "expense",
            "description": description,
            "amount": _money(amount_cents),
            "date": day.isoformat(),
            "category": cat,
            "is_paid": True,
            "key": key,
        }
        if payment_method:
            method = await self._resolve(
                "list_payment_methods", "Forma de pagamento", payment_method
            )
            args["payment_method"] = _text(method, "name")
            args["is_paid"] = _opt_text(method, "card_function") != CREDIT  # a card bill pays later
        await self._call("add_transaction", args)
        return Expense(key, amount_cents, cat, description, day)

    async def _transactions(self, year: int, month: int, kind: str) -> list[Row]:
        args: dict[str, object] = {"year": year, "month": month, "type": kind}
        return _rows(await self._call("list_transactions", args))

    async def list_expenses(self, year: int, month: int) -> tuple[Expense, ...]:
        return tuple(
            Expense(
                str(r.get("id")),
                _cents(r, "amount"),
                _opt_text(r, "category") or "",
                _text(r, "description"),
                _day(r, "date"),
            )
            for r in await self._transactions(year, month, "expense")
        )

    async def month_total(self, year: int, month: int) -> int:
        return (await self.summary(year, month)).expense_cents

    async def summary(self, year: int, month: int) -> MonthSummary:
        data = _row(await self._call("month_summary", {"year": year, "month": month}))
        by_category = sorted(
            (
                CategoryTotal(_text(c, "category"), _cents(c, "total"))
                for c in _rows(data.get("by_category"))
            ),
            key=lambda c: -c.cents,
        )
        pending = data.get("pending_count")
        return MonthSummary(
            _cents(data, "income"),
            _cents(data, "expense"),
            _cents(data, "balance"),
            pending if isinstance(pending, int) else 0,
            tuple(by_category[:TOP_CATEGORIES]),
        )

    async def bills(self, year: int, month: int) -> tuple[Bill, ...]:
        unpaid = (
            r for r in await self._transactions(year, month, "expense") if not r.get("is_paid")
        )
        return tuple(
            Bill(str(r.get("id")), _text(r, "description"), _cents(r, "amount"), _day(r, "date"))
            for r in sorted(unpaid, key=lambda r: _text(r, "date"))
        )

    async def mark_paid(self, bill_id: str) -> None:
        if not bill_id.isdigit():
            raise FinanceError(f"conta {bill_id} não encontrada")
        await self._call("update_transaction", {"id": int(bill_id), "is_paid": True})

    async def add_income(self, key: str, amount_cents: int, description: str, day: date) -> None:
        await self._call(
            "add_transaction",
            {
                "type": "income",
                "description": description,
                "amount": _money(amount_cents),
                "date": day.isoformat(),
                "is_paid": True,
                "key": key,
            },
        )

    async def cards(self, year: int, month: int) -> tuple[CardStatus, ...]:
        out: list[CardStatus] = []
        for card in _rows(await self._call("card_invoices", {"year": year, "month": month})):
            invoice = _row(card.get("invoice"))
            pct = _opt_text(card, "committed_pct")
            out.append(
                CardStatus(
                    _text(card, "card"),
                    _cents(invoice, "amount"),
                    _day(invoice, "due_date"),
                    _pct(pct),
                )
            )
        return tuple(out)
