from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

STATUSES = ("Planejada", "Feita", "Mínima", "Furou")
WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


@dataclass(frozen=True, slots=True)
class RoutineTask:
    """One planned block of the owner's week, as the weekly planner wrote it."""

    day: date
    start: str  # "HH:MM", or "" for a task without a time
    minutes: int | None
    title: str
    kind: str
    status: str
    minimum: str
    notes: str
    id: str = ""  # the Notion page id: code only, never shown to the model


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def task_line(task: RoutineTask) -> str:
    when = f"{WEEKDAYS[task.day.weekday()]} {task.day:%d/%m}"
    head = " ".join(p for p in (when, task.start, f"({task.minutes} min)" if task.minutes else ""))
    tags = ", ".join(p for p in (task.kind, task.status) if p)
    line = f"- {' '.join(head.split())} {task.title}" + (f" [{tags}]" if tags else "")
    if task.minimum:
        line += f" Mínimo: {task.minimum}."
    if task.notes:
        line += f" Notas: {task.notes}."
    return line


def render_routine(notes: str, tasks: Sequence[RoutineTask]) -> str:
    """Markdown for the vector index: one section per week, so a search lands on one week."""
    parts = ["# Notion"]
    if notes.strip():
        parts.append(f"## Rotina (página do Notion)\n{notes.strip()}")
    weeks: dict[date, list[RoutineTask]] = {}
    for task in sorted(tasks, key=lambda t: (t.day, t.start)):
        weeks.setdefault(week_start(task.day), []).append(task)
    for monday, items in weeks.items():
        sunday = monday + timedelta(days=6)
        lines = "\n".join(task_line(t) for t in items)
        parts.append(f"## Semana {monday:%d/%m} a {sunday:%d/%m}\n{lines}")
    return "\n\n".join(parts) + "\n"


def nudge_text(tasks: Sequence[RoutineTask]) -> str | None:
    """Spoken line for what is still undone today; a task with no status counts as planned."""
    pending = sorted((t for t in tasks if t.status in ("", "Planejada")), key=lambda t: t.start)
    if not pending:
        return None
    parts = [
        t.title + (f", versão mínima {_spoken(t.minimum)}" if t.minimum else "") for t in pending
    ]
    return f"Ainda falta hoje: {'; '.join(parts)}."


def _spoken(text: str) -> str:
    return re.sub(r"\bmin\b\.?", "minutos", text)  # Piper reads "min" letter by letter
