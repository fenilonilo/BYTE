from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, time

from app.domain.exceptions import ConfigError, ToolArgumentError

FRONTS = ("go", "corrida")
RUN_WEEKDAYS = frozenset({0, 2, 4})  # Monday, Wednesday, Friday
MAX_WEEKS = 12
RUN_BLOCK_COLUMN = 2
MAX_SPOKEN = 400

GO_HEADING = re.compile(r"^### \W*Dia (\d+) — \S+ (\d\d)/(\d\d) · (.+?)\s*$")
GO_PRACTICE = re.compile(r"\*\*[^*]*Prática:\*\*\s*(.+)")
GO_MINIMUM = re.compile(r"\*\*[^*]*Mínimo:\*\*\s*(.+)")
RUN_START = re.compile(r"\((\d\d)/(\d\d)/(\d{4})")
RUN_ROW = re.compile(r"^\|\s*\*\*C(\d+)\*\*\s*\|")
RUN_MINIMUM = re.compile(r"mínimo\):\*\*\s*([^.]+)")
RUN_HOLIDAYS = re.compile(r"Feriados sem corrida:\*\*(.+)")
DATE = re.compile(r"(\d\d)/(\d\d)")
BLOCK_ALERT = re.compile(r"(\w+)@(\d\d):(\d\d)@([\d,\-]+)")


@dataclass(frozen=True, slots=True)
class Card:
    label: str  # "Dia 7" or "Semana 2"
    title: str  # the exercise name, or the session block
    body: str
    minimum: str = ""


@dataclass(frozen=True, slots=True)
class BlockAlert:
    front: str
    at: time
    weekdays: frozenset[int]


def _plain(text: str) -> str:
    """Markup and emoji out: Piper reads what is left."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*`]", "", text)
    return re.sub(r"[^\w\s.,:;!?()/%+\-–—§×']", "", text).strip()  # noqa: RUF001


def _is_boundary(line: str) -> bool:
    return line.startswith(("## ", "### ")) or line.strip() == "---"


def _go_span(lines: list[str], day: date) -> tuple[int, int] | None:
    """Heading line index and the index where the card body ends (exclusive)."""
    for i, line in enumerate(lines):
        m = GO_HEADING.match(line)
        if m and (int(m[2]), int(m[3])) == (day.day, day.month):
            end = next((j for j in range(i + 1, len(lines)) if _is_boundary(lines[j])), len(lines))
            while end > i + 1 and not lines[end - 1].strip():
                end -= 1
            return i, end
    return None


def go_card(text: str, day: date) -> Card | None:
    lines = text.splitlines()
    span = _go_span(lines, day)
    if span is None:
        return None
    start, end = span
    m = GO_HEADING.match(lines[start])
    assert m is not None
    body = "\n".join(lines[start + 1 : end])
    minimum = GO_MINIMUM.search(body)
    return Card(f"Dia {int(m[1])}", _plain(m[4]), body, _plain(minimum[1]) if minimum else "")


def replace_go_card(text: str, day: date, new_text: str) -> str:
    lines = text.splitlines()
    span = _go_span(lines, day)
    if span is None:
        raise ToolArgumentError("não há card do Go nesse dia")
    new = new_text.strip("\n").splitlines()
    if any(_is_boundary(line) for line in new):
        raise ToolArgumentError("o texto não pode ter títulos (##) nem '---'")
    start, end = span
    return _join([*lines[: start + 1], *new, *lines[end:]], text)


def _join(lines: list[str], original: str) -> str:
    return "\n".join(lines) + ("\n" if original.endswith("\n") else "")


def _is_holiday(text: str, day: date) -> bool:
    m = RUN_HOLIDAYS.search(text)
    return bool(m) and any(
        (int(d), int(mo)) == (day.day, day.month) for d, mo in DATE.findall(m[1])
    )


def _run_row(lines: list[str], text: str, day: date) -> tuple[int, int] | None:
    """Week (1..12) and table row of `day`; None off Mon/Wed/Fri, on holidays or off-plan."""
    start = RUN_START.search(text)
    if start is None or day.weekday() not in RUN_WEEKDAYS or _is_holiday(text, day):
        return None
    week = (day - date(int(start[3]), int(start[2]), int(start[1]))).days // 7 + 1
    if not 1 <= week <= MAX_WEEKS:
        return None
    for i, line in enumerate(lines):
        if (m := RUN_ROW.match(line)) and int(m[1]) == week:
            return week, i
    return None


def run_session(text: str, day: date) -> Card | None:
    lines = text.splitlines()
    found = _run_row(lines, text, day)
    if found is None:
        return None
    week, row = found
    cells = [c.strip() for c in lines[row].strip().strip("|").split("|")]
    minimum = RUN_MINIMUM.search(text)
    return Card(
        f"Semana {week}",
        _plain(cells[RUN_BLOCK_COLUMN]),
        lines[row],
        _plain(minimum[1]) if minimum else "",
    )


def replace_run_session(text: str, day: date, new_text: str) -> str:
    lines = text.splitlines()
    found = _run_row(lines, text, day)
    if found is None:
        raise ToolArgumentError("não há sessão de corrida nesse dia")
    if "|" in new_text or "\n" in new_text.strip():
        raise ToolArgumentError("o texto da sessão é uma linha, sem '|'")
    cells = lines[found[1]].strip().strip("|").split("|")
    cells[RUN_BLOCK_COLUMN] = f" {new_text.strip()} "
    lines[found[1]] = "|" + "|".join(cells) + "|"
    return _join(lines, text)


def spoken(card: Card, front: str) -> str:
    """Short text for the ear: what to do, then the minimum version."""
    if front == "go":
        practice = GO_PRACTICE.search(card.body)
        parts = [f"{card.label}, {card.title.rstrip('.')}."]
        if practice:
            parts.append(f"Prática: {_plain(practice[1]).rstrip('.')}.")
    else:
        parts = [f"{card.label}: {card.title.rstrip('.')}."]
    if card.minimum:
        parts.append(f"Mínimo: {card.minimum.rstrip('.')}.")
    return " ".join(parts)[:MAX_SPOKEN]


def alert_text(card: Card, front: str) -> str:
    name = "Go" if front == "go" else "Corrida"
    return f"{name} em 5 minutos: {card.label.lower()}, {card.title.rstrip('.')}."


def _weekdays(spec: str) -> frozenset[int]:
    days: set[int] = set()
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        days.update(range(int(lo), int(hi or lo) + 1))
    if not days or not days <= set(range(7)):
        raise ValueError
    return frozenset(days)


def parse_block_alerts(raw: str) -> tuple[BlockAlert, ...]:
    """`go@18:55@0-4,corrida@17:55@0,2,4` -> alerts. Bad input -> ConfigError."""
    alerts: list[BlockAlert] = []
    for item in re.split(r",(?=[A-Za-z])", raw.strip()):
        if not item.strip():
            continue
        m = BLOCK_ALERT.fullmatch(item.strip())
        try:
            if m is None or m[1] not in FRONTS:
                raise ValueError
            alerts.append(BlockAlert(m[1], time(int(m[2]), int(m[3])), _weekdays(m[4])))
        except ValueError:
            raise ConfigError(f"bloco inválido: {item.strip()!r} (use frente@HH:MM@dias)") from None
    return tuple(alerts)
