# ruff: noqa: RUF001
from __future__ import annotations

from datetime import date, time

import pytest

from app.domain.exceptions import ConfigError, ToolArgumentError
from app.domain.plans import (
    alert_text,
    go_card,
    parse_block_alerts,
    replace_go_card,
    replace_run_session,
    run_session,
    spoken,
)
from tests.fakes.plans import GO, RUN

pytestmark = pytest.mark.unit


def test_go_card_title_label_and_body() -> None:
    card = go_card(GO, date(2026, 12, 8))
    assert card is not None
    assert (card.label, card.title, card.minimum) == ("Dia 7", "contapalavras", "1 teste passando.")
    assert "Lê **§2**" in card.body
    assert "Dia 28" not in card.body


def test_go_card_stops_at_the_next_card() -> None:
    card = go_card(GO, date(2026, 12, 7))
    assert card is not None
    assert "contapalavras" not in card.body
    assert "go test ./semana-02-colecoes/fatias -v" in card.body


def test_go_card_last_day_and_no_card_days() -> None:
    last = go_card(GO, date(2027, 1, 8))
    assert last is not None
    assert last.label == "Dia 28"
    assert "Checklist" not in last.body
    assert go_card(GO, date(2026, 12, 5)) is None  # Saturday
    assert go_card(GO, date(2026, 12, 25)) is None  # holiday


def test_go_spoken_has_exercise_and_minimum_capped() -> None:
    card = go_card(GO, date(2026, 12, 7))
    assert card is not None
    assert spoken(card, "go") == (
        "Dia 6, fatias. Prática: semana-02-colecoes/fatias/exercicio.go. Mínimo: Soma passando."
    )


def test_go_spoken_is_capped() -> None:
    long = GO.replace("segue os 6 passos do §5.", "x " * 400)
    card = go_card(long, date(2027, 1, 8))
    assert card is not None
    assert len(spoken(card, "go")) <= 400


@pytest.mark.parametrize(
    ("day", "label", "block"),
    [
        (
            date(2026, 11, 30),
            "Semana 1",
            "20 min caminhada rápida (ritmo de tô atrasado). Zero corrida.",
        ),
        (date(2026, 12, 9), "Semana 2", "8× (30 seg trote + 2 min caminhada)"),
        (date(2026, 12, 23), "Semana 4", "6× (1min30 trote + 2 min caminhada)"),
        (
            date(2027, 2, 19),
            "Semana 12",
            "25 min trote contínuo (3ª sessão: 30 min se estiver bem)",
        ),
    ],
)
def test_run_session_by_week(day: date, label: str, block: str) -> None:
    card = run_session(RUN, day)
    assert card is not None
    assert (card.label, card.title) == (label, block)
    assert card.minimum == "15 min caminhando"


@pytest.mark.parametrize(
    "day",
    [
        date(2026, 12, 1),  # Tuesday
        date(2026, 12, 5),  # Saturday
        date(2026, 12, 25),  # Friday, holiday
        date(2027, 1, 1),  # Friday, holiday
        date(2026, 11, 23),  # before the plan
        date(2027, 2, 22),  # after week 12
        date(2026, 12, 14),  # week 3 has no row in the excerpt
    ],
)
def test_run_session_none_when_not_a_session_day(day: date) -> None:
    assert run_session(RUN, day) is None


def test_run_spoken() -> None:
    card = run_session(RUN, date(2026, 12, 7))
    assert card is not None
    assert spoken(card, "corrida") == (
        "Semana 2: 8× (30 seg trote + 2 min caminhada). Mínimo: 15 min caminhando."
    )
    assert alert_text(card, "corrida") == (
        "Corrida em 5 minutos: semana 2, 8× (30 seg trote + 2 min caminhada)."
    )


def test_replace_go_card_keeps_heading_and_neighbours() -> None:
    out = replace_go_card(GO, date(2026, 12, 8), "**🧠 Teoria:** nova.\n**🪫 Mínimo:** 5 min.")
    card = go_card(out, date(2026, 12, 8))
    assert card is not None
    assert card.body == "**🧠 Teoria:** nova.\n**🪫 Mínimo:** 5 min."
    assert "### 📅 Dia 07 — Ter 08/12 · contapalavras" in out
    assert go_card(out, date(2026, 12, 7)) == go_card(GO, date(2026, 12, 7))
    assert go_card(out, date(2027, 1, 8)) == go_card(GO, date(2027, 1, 8))
    assert out.endswith("\n")


def test_replace_go_card_refuses_headings_rules_and_missing_days() -> None:
    with pytest.raises(ToolArgumentError):
        replace_go_card(GO, date(2026, 12, 8), "ok\n### 📅 Dia 99")
    with pytest.raises(ToolArgumentError):
        replace_go_card(GO, date(2026, 12, 8), "ok\n---")
    with pytest.raises(ToolArgumentError):
        replace_go_card(GO, date(2026, 12, 5), "x")


def test_replace_run_session_only_touches_the_block_cell() -> None:
    out = replace_run_session(RUN, date(2026, 12, 7), "**6× (30 seg trote + 2 min caminhada)**")
    row = next(line for line in out.splitlines() if line.startswith("| **C2**"))
    assert row == "| **C2** | 07 · 09 · 11/12 | **6× (30 seg trote + 2 min caminhada)** | 30 min |"
    assert out.count("\n") == RUN.count("\n")
    with pytest.raises(ToolArgumentError):
        replace_run_session(RUN, date(2026, 12, 7), "a | b")
    with pytest.raises(ToolArgumentError):
        replace_run_session(RUN, date(2026, 12, 25), "x")


def test_parse_block_alerts() -> None:
    go, run = parse_block_alerts("go@18:55@0-4,corrida@17:55@0,2,4")
    assert (go.front, go.at, go.weekdays) == ("go", time(18, 55), frozenset({0, 1, 2, 3, 4}))
    assert (run.front, run.at, run.weekdays) == ("corrida", time(17, 55), frozenset({0, 2, 4}))
    assert parse_block_alerts("") == ()


@pytest.mark.parametrize(
    "raw", ["go@25:00@0", "yoga@18:00@0", "go@18:00@9", "go@18:00", "go@18:00@4-1"]
)
def test_parse_block_alerts_rejects_garbage(raw: str) -> None:
    with pytest.raises(ConfigError):
        parse_block_alerts(raw)


def test_a_title_ending_in_a_period_is_not_doubled() -> None:
    card = run_session(RUN, date(2026, 11, 30))
    assert card is not None
    assert ".." not in spoken(card, "corrida")
    assert ".." not in alert_text(card, "corrida")
