from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import DiaryNotFoundError
from app.ports.diary import DiaryPort

if TYPE_CHECKING:
    from datetime import datetime

    from app.domain.diary import DiaryEntry


class InMemoryDiary(DiaryPort):
    def __init__(self) -> None:
        self._items: dict[str, DiaryEntry] = {}

    async def add(self, entry: DiaryEntry) -> None:
        self._items.setdefault(entry.id, entry)

    async def list(self, since: datetime) -> tuple[DiaryEntry, ...]:
        found = (e for e in self._items.values() if e.at >= since)
        return tuple(sorted(found, key=lambda e: e.at, reverse=True))

    async def remove(self, entry_id: str) -> None:
        if self._items.pop(entry_id, None) is None:
            raise DiaryNotFoundError(f"Unknown diary entry: {entry_id!r}")
