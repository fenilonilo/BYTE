from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

MEMORY_PREFIX = "Memória do dono:"
MAX_FACT_CHARS = 200
_SECRET_WORDS = re.compile(r"\b(senha|password|token|pin|cvv)\b", re.IGNORECASE)
_LONG_NUMBER = re.compile(r"(?:\d[ -]?){12,}")  # card numbers come with spaces or dashes


@dataclass(frozen=True, slots=True)
class MemoryFact:
    id: str
    text: str
    created_at: datetime


def looks_secret(text: str) -> bool:
    return bool(_SECRET_WORDS.search(text) or _LONG_NUMBER.search(text))


def memory_line(facts: Iterable[MemoryFact], max_chars: int) -> str:
    """Newest facts first, cut at `max_chars`; empty when nothing fits."""
    line = MEMORY_PREFIX
    for fact in sorted(facts, key=lambda f: f.created_at, reverse=True):
        candidate = f"{line}{';' if line != MEMORY_PREFIX else ''} {fact.text}"
        if len(candidate) > max_chars:
            break
        line = candidate
    return "" if line == MEMORY_PREFIX else line
