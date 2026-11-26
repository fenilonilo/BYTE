from __future__ import annotations

from datetime import date

import pytest

from app.domain.routine import RoutineTask, render_routine, week_start


def task(
    day: date,
    start: str,
    title: str,
    *,
    minutes: int | None = None,
    kind: str = "",
    status: str = "",
    minimum: str = "",
    notes: str = "",
) -> RoutineTask:
    return RoutineTask(day, start, minutes, title, kind, status, minimum, notes)


@pytest.mark.unit
def test_week_start_is_monday() -> None:
    assert week_start(date(2026, 12, 3)) == date(2026, 11, 30)


@pytest.mark.unit
def test_render_groups_tasks_by_week_in_order() -> None:
    tasks = [
        task(date(2026, 12, 7), "18:00", "Corrida C2"),
        task(
            date(2026, 11, 30),
            "19:00",
            "Go fizzbuzz",
            minutes=90,
            kind="Go",
            status="Feita",
            minimum="1 teste passando",
            notes="ok",
        ),
        task(date(2026, 11, 30), "18:00", "Corrida C1"),
    ]
    assert render_routine("Só Go e corrida.", tasks) == (
        "# Notion\n\n"
        "## Rotina (página do Notion)\nSó Go e corrida.\n\n"
        "## Semana 30/11 a 06/12\n"
        "- seg 30/11 18:00 Corrida C1\n"
        "- seg 30/11 19:00 (90 min) Go fizzbuzz [Go, Feita]"
        " Mínimo: 1 teste passando. Notas: ok.\n\n"
        "## Semana 07/12 a 13/12\n"
        "- seg 07/12 18:00 Corrida C2\n"
    )


@pytest.mark.unit
def test_render_without_notes_or_tasks_is_just_the_title() -> None:
    assert render_routine("  ", []) == "# Notion\n"
