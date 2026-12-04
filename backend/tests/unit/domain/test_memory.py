from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.memory import MemoryFact, looks_secret, memory_line

AT = datetime(2026, 10, 21, 9, 0, tzinfo=UTC)


def facts(*texts: str) -> list[MemoryFact]:
    return [MemoryFact(f"f{i}", t, AT + timedelta(minutes=i)) for i, t in enumerate(texts)]


def test_line_is_newest_first() -> None:
    assert memory_line(facts("velho", "novo"), 1500) == "Memória do dono: novo; velho"


def test_line_is_empty_without_facts() -> None:
    assert memory_line([], 1500) == ""


def test_line_stops_at_the_cap_keeping_the_newest() -> None:
    line = memory_line(facts("a" * 50, "b" * 50, "c" * 50), 90)
    assert line == f"Memória do dono: {'c' * 50}"
    assert len(line) <= 90


def test_line_is_empty_when_even_the_newest_does_not_fit() -> None:
    assert memory_line(facts("x" * 100), 30) == ""


@pytest.mark.parametrize(
    "text",
    [
        "a senha do wifi é abc",
        "Password do banco",
        "o token da api",
        "PIN 1234",
        "cvv 123",
        "cartão 4111111111111111",
        "cartão 4111 1111 1111 1111",
    ],
)
def test_secrets_are_detected(text: str) -> None:
    assert looks_secret(text)


@pytest.mark.parametrize(
    "text", ["prefere o ar em 23", "mãe se chama Ana", "pinça na gaveta", "telefone 11 98765 4321"]
)
def test_ordinary_facts_pass(text: str) -> None:
    assert not looks_secret(text)
