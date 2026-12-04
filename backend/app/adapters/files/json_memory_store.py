from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from app.domain.exceptions import MemoryNotFoundError
from app.domain.memory import MemoryFact
from app.ports.memory import MemoryStorePort

if TYPE_CHECKING:
    from pathlib import Path


def _encode(f: MemoryFact) -> dict[str, str]:
    return {"id": f.id, "text": f.text, "created_at": f.created_at.isoformat()}


def _decode(raw: dict[str, Any]) -> MemoryFact:
    return MemoryFact(raw["id"], raw["text"], datetime.fromisoformat(raw["created_at"]))


class JsonMemoryStore(MemoryStorePort):
    """The whole list in one JSON file, rewritten atomically on every change."""

    # ponytail: one file, fine for a household's facts; Postgres replaces it behind the port

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()
        try:
            raw: list[dict[str, Any]] = (
                json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            )
            self._items = {f.id: f for f in map(_decode, raw)}
        except (ValueError, KeyError, TypeError):
            # a bad file must not stop the boot; set it aside so nothing the owner said is lost
            path.replace(path.with_name(f"{path.name}.corrupt-{int(time.time())}"))
            self._items = {}

    async def all(self) -> tuple[MemoryFact, ...]:
        return tuple(sorted(self._items.values(), key=lambda f: f.created_at))

    async def put(self, fact: MemoryFact) -> None:
        self._items[fact.id] = fact
        await self._save()

    async def remove(self, fact_id: str) -> None:
        if self._items.pop(fact_id, None) is None:
            raise MemoryNotFoundError(f"Unknown memory: {fact_id!r}")
        await self._save()

    async def _save(self) -> None:
        text = json.dumps([_encode(f) for f in self._items.values()], ensure_ascii=False)
        async with self._lock:
            await asyncio.to_thread(self._write, text)

    def _write(self, text: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self._path)
