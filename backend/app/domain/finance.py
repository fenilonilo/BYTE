from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category: str
    cents: int


@dataclass(frozen=True, slots=True)
class MonthSummary:
    income_cents: int
    expense_cents: int
    balance_cents: int
    pending_count: int
    top: tuple[CategoryTotal, ...]


@dataclass(frozen=True, slots=True)
class Bill:
    id: str
    description: str
    amount_cents: int
    due: date


@dataclass(frozen=True, slots=True)
class CardStatus:
    name: str
    invoice_cents: int
    due: date | None
    used_pct: float | None


def brl(cents: int) -> str:
    return f"R$ {cents // 100},{cents % 100:02d}"


def reais_words(cents: int) -> str:
    """'380 reais' or '12 reais e 50 centavos': a form Piper reads naturally."""
    reais, rest = divmod(cents, 100)
    text = f"{reais} {'real' if reais == 1 else 'reais'}"
    return f"{text} e {rest} centavos" if rest else text
