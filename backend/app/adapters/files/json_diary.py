from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from typing import TYPE_CHECKING, Any

from app.domain.diary import DiaryEntry
from app.domain.exceptions import DiaryError, DiaryNotFoundError
from app.ports.diary import DiaryPort

if TYPE_CHECKING:
    from pathlib import Path

_MONTHS = "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"
_UNREADABLE = "não consegui ler o diário; não mexi em nada para não perder o que já existe"


def _encode(e: DiaryEntry) -> dict[str, str]:
    return {"id": e.id, "at": e.at.isoformat(), "text": e.text, "summary": e.summary}


def _decode(raw: dict[str, Any]) -> DiaryEntry:
    return DiaryEntry(raw["id"], datetime.fromisoformat(raw["at"]), raw["text"], raw["summary"])


def _read(path: Path) -> list[DiaryEntry]:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise TypeError
        return [_decode(r) for r in raw]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DiaryError(_UNREADABLE) from exc


class JsonDiary(DiaryPort):
    """One private `YYYY-MM.json` per month, replaced atomically.

    A month that cannot be read is never written over."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._lock = asyncio.Lock()

    async def add(self, entry: DiaryEntry) -> None:
        async with self._lock:
            await asyncio.to_thread(self._add, entry)

    async def list(self, since: datetime) -> tuple[DiaryEntry, ...]:
        async with self._lock:
            return await asyncio.to_thread(self._list, since)

    async def remove(self, entry_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._remove, entry_id)

    def _add(self, entry: DiaryEntry) -> None:
        path = self._dir / f"{entry.at:%Y-%m}.json"
        entries = _read(path)
        if all(e.id != entry.id for e in entries):
            self._write(path, [*entries, entry])

    def _list(self, since: datetime) -> tuple[DiaryEntry, ...]:
        first = f"{since:%Y-%m}"
        found = [
            entry
            for path in self._dir.glob(_MONTHS)
            if path.stem >= first
            for entry in _read(path)
            if entry.at >= since
        ]
        return tuple(sorted(found, key=lambda e: e.at, reverse=True))

    def _remove(self, entry_id: str) -> None:
        unreadable: DiaryError | None = None
        for path in sorted(self._dir.glob(_MONTHS), reverse=True):
            try:
                entries = _read(path)
            except DiaryError as exc:
                unreadable = exc
                continue
            kept = [e for e in entries if e.id != entry_id]
            if len(kept) < len(entries):
                self._write(path, kept)
                return
        if unreadable is not None:
            raise unreadable
        raise DiaryNotFoundError(f"Unknown diary entry: {entry_id!r}")

    def _write(self, path: Path, entries: list[DiaryEntry]) -> None:
        try:
            if not entries:
                path.unlink()
                return
            self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._dir.chmod(0o700)
            tmp = path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump([_encode(e) for e in entries], file, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError as exc:
            raise DiaryError("não consegui gravar o diário") from exc
