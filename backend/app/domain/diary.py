from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

MAX_TEXT_CHARS = 4000
MAX_SUMMARY_CHARS = 120
MAX_TASKS = 10
MAX_TASK_CHARS = 120


@dataclass(frozen=True, slots=True)
class DiaryEntry:
    id: str
    at: datetime  # the owner's local time: it picks the month
    text: str
    summary: str


def tidy(value: str, limit: int) -> str:
    """Control characters become spaces (a lone surrogate could not even be written)."""
    spaced = "".join(" " if unicodedata.category(c) in ("Cc", "Cs") else c for c in value)
    return spaced.strip()[:limit]
