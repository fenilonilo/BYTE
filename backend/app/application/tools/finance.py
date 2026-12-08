from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import (
    date_arg,
    int_arg,
    matches,
    object_schema,
    opt_int,
    opt_str,
    str_arg,
)
from app.domain.briefing import MONTHS
from app.domain.exceptions import ToolArgumentError
from app.domain.finance import brl
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import date, datetime

    from app.ports.expenses import ExpensesPort

MAX_LISTED = 10
MONTHS_IN_YEAR = 12


def _month_arg(args: Mapping[str, object]) -> int:
    month = int_arg(args, "month")
    if not 1 <= month <= MONTHS_IN_YEAR:
        raise ToolArgumentError("month deve estar entre 1 e 12")
    return month


def _positive(args: Mapping[str, object]) -> int:
    amount = int_arg(args, "amount_cents")
    if amount <= 0:
        raise ToolArgumentError("amount_cents deve ser positivo")
    return amount


class AddExpense(Tool):
    spec = ToolSpec(
        name="add_expense",
        description="Registra um gasto. Exige confirmação do usuário.",
        parameters=object_schema(
            {
                "amount_cents": ("integer", "Valor em centavos, ex.: R$ 50,00 = 5000."),
                "category": ("string", "Categoria, ex.: mercado."),
                "description": ("string", "Descrição curta."),
                "date": ("string", "Dia do gasto no formato AAAA-MM-DD."),
                "payment_method": ("string", "Forma de pagamento, se o usuário disse."),
            },
            required=("amount_cents", "category", "description", "date"),
        ),
        segment="finance",
        requires_confirmation=True,
    )

    def __init__(self, expenses: ExpensesPort) -> None:
        self._expenses = expenses

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        expense = await self._expenses.add_expense(
            key,
            _positive(args),
            str_arg(args, "category"),
            str_arg(args, "description"),
            date_arg(args, "date"),
            payment_method=opt_str(args, "payment_method"),
        )
        return f"Gasto registrado: {brl(expense.amount_cents)} em {expense.category}"

    def summarize(self, args: Mapping[str, object]) -> str:
        return (
            f"Registrar gasto de {brl(int_arg(args, 'amount_cents'))} "
            f"em {str_arg(args, 'category')}: {str_arg(args, 'description')}"
        )


class MonthTotal(Tool):
    spec = ToolSpec(
        name="month_total",
        description="Total gasto em um mês.",
        parameters=object_schema(
            {"year": ("integer", "Ano, ex.: 2026."), "month": ("integer", "Mês de 1 a 12.")}
        ),
        segment="finance",
    )

    def __init__(self, expenses: ExpensesPort) -> None:
        self._expenses = expenses

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        year, month = int_arg(args, "year"), _month_arg(args)
        total = await self._expenses.month_total(year, month)
        return f"Total de {month:02d}/{year}: {brl(total)}"


class FinanceSummary(Tool):
    spec = ToolSpec(
        name="finance_summary",
        description="Resumo do mês: entradas, saídas, saldo e maiores categorias.",
        parameters=object_schema(
            {"month": ("integer", "Mês de 1 a 12; omita para o atual.")}, required=()
        ),
        segment="finance",
    )

    def __init__(self, expenses: ExpensesPort, clock: Callable[[], datetime]) -> None:
        self._expenses = expenses
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        today = self._clock().date()
        month = opt_int(args, "month") or today.month
        if not 1 <= month <= MONTHS_IN_YEAR:
            raise ToolArgumentError("month deve estar entre 1 e 12")
        # a month later than this one was last year's: "resumo de dezembro" asked in January
        s = await self._expenses.summary(today.year - (month > today.month), month)
        text = (
            f"{MONTHS[month - 1].capitalize()}: entrou {brl(s.income_cents)}, "
            f"saiu {brl(s.expense_cents)}, saldo {brl(s.balance_cents)}"
        )
        if s.top:
            text += "; maiores: " + ", ".join(f"{c.category} {brl(c.cents)}" for c in s.top)
        if s.pending_count:
            noun = "conta pendente" if s.pending_count == 1 else "contas pendentes"
            text += f"; {s.pending_count} {noun}"
        return text + "."


class PendingBills(Tool):
    spec = ToolSpec(
        name="pending_bills",
        description="Contas do mês ainda não pagas, por vencimento.",
        parameters=object_schema({}),
        segment="finance",
    )

    def __init__(self, expenses: ExpensesPort, clock: Callable[[], datetime]) -> None:
        self._expenses = expenses
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        today = self._clock().date()
        bills = await self._expenses.bills(today.year, today.month)
        if not bills:
            return "Nenhuma conta pendente neste mês."
        return "; ".join(
            f"{b.description} {brl(b.amount_cents)} dia {b.due.day}" for b in bills[:MAX_LISTED]
        )


class PayBill(Tool):
    spec = ToolSpec(
        name="pay_bill",
        description="Marca como paga uma conta pendente do mês, pelo nome. Exige confirmação.",
        parameters=object_schema({"description": ("string", "Nome da conta, ex.: Unimed.")}),
        segment="finance",
        requires_confirmation=True,
    )

    def __init__(self, expenses: ExpensesPort, clock: Callable[[], datetime]) -> None:
        self._expenses = expenses
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        today = self._clock().date()
        bills = await self._expenses.bills(today.year, today.month)
        bill_id = args.get("bill_id")  # panel only: an id outside the unpaid list is refused
        if bill_id is not None:
            found = [b for b in bills if b.id == bill_id]
            if not found:
                raise ToolArgumentError("Conta não está entre as pendentes do mês.")
        else:
            name = str_arg(args, "description")
            found = [b for b in bills if matches(name, b.description)]
            if not found:
                return f"Nenhuma conta pendente parecida com {name}."
        if len(found) > 1:
            listed = "; ".join(f"{b.description} {brl(b.amount_cents)}" for b in found[:MAX_LISTED])
            return f"Mais de uma conta combina: {listed}. Diga qual."
        await self._expenses.mark_paid(found[0].id)
        return f"Conta paga: {found[0].description}, {brl(found[0].amount_cents)}"

    def summarize(self, args: Mapping[str, object]) -> str:
        return f"Marcar como paga a conta {str_arg(args, 'description')}"


class AddIncome(Tool):
    spec = ToolSpec(
        name="add_income",
        description="Registra uma entrada de dinheiro. Exige confirmação do usuário.",
        parameters=object_schema(
            {
                "amount_cents": ("integer", "Valor em centavos."),
                "description": ("string", "Descrição curta, ex.: salário."),
                "date": ("string", "Dia no formato AAAA-MM-DD; omita para hoje."),
            },
            required=("amount_cents", "description"),
        ),
        segment="finance",
        requires_confirmation=True,
    )

    def __init__(self, expenses: ExpensesPort, clock: Callable[[], datetime]) -> None:
        self._expenses = expenses
        self._clock = clock

    def _day(self, args: Mapping[str, object]) -> date:
        return date_arg(args, "date") if args.get("date") is not None else self._clock().date()

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        amount = _positive(args)
        await self._expenses.add_income(key, amount, str_arg(args, "description"), self._day(args))
        return f"Entrada registrada: {brl(amount)}"

    def summarize(self, args: Mapping[str, object]) -> str:
        return (
            f"Registrar entrada de {brl(int_arg(args, 'amount_cents'))}: "
            f"{str_arg(args, 'description')}"
        )


class CardStatusTool(Tool):
    spec = ToolSpec(
        name="card_status",
        description="Fatura e uso do limite de cada cartão neste mês.",
        parameters=object_schema({}),
        segment="finance",
    )

    def __init__(self, expenses: ExpensesPort, clock: Callable[[], datetime]) -> None:
        self._expenses = expenses
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        today = self._clock().date()
        cards = await self._expenses.cards(today.year, today.month)
        if not cards:
            return "Nenhum cartão encontrado."
        parts: list[str] = []
        for c in cards:
            part = f"{c.name}: fatura {brl(c.invoice_cents)}"
            if c.due is not None:
                part += f" vence dia {c.due.day}"
            if c.used_pct is not None:
                part += f", {c.used_pct:.0f}% do limite"
            parts.append(part)
        return "; ".join(parts)
