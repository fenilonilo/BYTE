from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, time, timedelta
from typing import TYPE_CHECKING

from app.domain.briefing import WEEKDAYS
from app.domain.exceptions import ConfigError
from app.domain.finance import reais_words

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.finance import MonthSummary
    from app.domain.routine import RoutineTask
    from app.domain.world import Expense

SCHEDULE = re.compile(r"([0-6])@(\d\d):(\d\d)")
DONE = ("Feita", "Mínima")
RUNNING = "corrida"
NEXT_ITEMS = 3
TOP_CATEGORIES = 2
_LABELS = (
    ("Feita", "feita", "feitas"),
    ("Mínima", "mínima", "mínimas"),
    ("Furou", "furou", "furaram"),
    ("Planejada", "ainda planejada", "ainda planejadas"),
)


@dataclass(frozen=True, slots=True)
class WeeklySchedule:
    weekday: int  # Monday = 0
    at: time


def parse_weekly_report(raw: str) -> WeeklySchedule | None:
    """`6@15:45` -> Sunday 15:45. Empty -> off. Bad input -> ConfigError."""
    if not raw.strip():
        return None
    m = SCHEDULE.fullmatch(raw.strip())
    try:
        if m is None:
            raise ValueError
        return WeeklySchedule(int(m[1]), time(int(m[2]), int(m[3])))
    except ValueError:
        raise ConfigError(f"relatório inválido: {raw.strip()!r} (use dia@HH:MM)") from None


def week_id(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"week-{year}-{week:02d}"


def counts_line(tasks: Sequence[RoutineTask]) -> str | None:
    by_kind: dict[str, Counter[str]] = {}
    for t in tasks:
        by_kind.setdefault(t.kind or "Sem tipo", Counter())[t.status or "Planejada"] += 1
    if not by_kind:
        return None
    groups: list[str] = []
    for kind, c in sorted(by_kind.items()):
        parts = [f"{c[s]} {one if c[s] == 1 else many}" for s, one, many in _LABELS if c[s]]
        groups.append(f"{kind}, {', '.join(parts)}")
    return f"Tarefas da semana: {'; '.join(groups)}."


def streak_days(tasks: Sequence[RoutineTask], today: date) -> int:
    """Days back from `today` with every task Feita or Mínima; days without tasks are skipped."""
    by_day: dict[date, list[RoutineTask]] = {}
    for t in tasks:
        if t.day <= today:
            by_day.setdefault(t.day, []).append(t)
    streak = 0
    for day in sorted(by_day, reverse=True):
        if any(t.status not in DONE for t in by_day[day]):
            break
        streak += 1
    return streak


def streak_line(tasks: Sequence[RoutineTask], today: date) -> str | None:
    n = streak_days(tasks, today)
    return f"Sequência atual: {n} dia{'s' if n > 1 else ''} em dia." if n else None


def running_line(tasks: Sequence[RoutineTask]) -> str | None:
    n = sum(1 for t in tasks if t.kind.casefold() == RUNNING and t.status in DONE)
    return f"Corridas feitas: {n}." if n else None


def money_line(
    expenses: Sequence[Expense], since: date, summary: MonthSummary | None = None
) -> str | None:
    week = [e for e in expenses if e.day >= since]
    parts: list[str] = []
    if week:
        by_cat: Counter[str] = Counter()
        for e in week:
            by_cat[e.category] += e.amount_cents
        top = ", ".join(c for c, _ in by_cat.most_common(TOP_CATEGORIES))
        parts.append(f"Gastos dos últimos 7 dias: {reais_words(by_cat.total())}, mais em {top}.")
    if summary is not None and (summary.income_cents or summary.expense_cents):
        sign = "negativo " if summary.balance_cents < 0 else ""
        parts.append(f"Saldo do mês: {sign}{reais_words(abs(summary.balance_cents))}.")
    return " ".join(parts) or None


def next_week_line(tasks: Sequence[RoutineTask]) -> str | None:
    first = sorted(tasks, key=lambda t: t.start)[:NEXT_ITEMS]
    if not first:
        return None
    day = WEEKDAYS[first[0].day.weekday()].split("-")[0].capitalize()
    return f"{day} começa com: {', '.join(t.title for t in first)}."


def next_monday(today: date) -> date:
    return today - timedelta(days=today.weekday()) + timedelta(days=7)
