from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from app.domain.actions import Repeat, ScheduledAction
from app.domain.exceptions import ActionNotFoundError
from app.ports.actions import ActionStorePort

if TYPE_CHECKING:
    from pathlib import Path


def _encode(a: ScheduledAction) -> dict[str, Any]:
    return {
        "id": a.id,
        "tool": a.tool,
        "args": dict(a.args),
        "at": a.at.isoformat(),
        "label": a.label,
        "repeat": a.repeat.value,
    }


def _decode(raw: dict[str, Any]) -> ScheduledAction:
    return ScheduledAction(
        id=raw["id"],
        tool=raw["tool"],
        args=dict(raw["args"]),
        at=datetime.fromisoformat(raw["at"]),
        label=raw["label"],
        repeat=Repeat(raw["repeat"]),
    )


class JsonActionStore(ActionStorePort):
    """The whole list in one JSON file, rewritten atomically on every change."""

    # ponytail: one file, fine for a household's schedule; Postgres replaces it behind the port

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()
        try:
            raw: list[dict[str, Any]] = (
                json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            )
            self._items = {a.id: a for a in map(_decode, raw)}
        except (ValueError, KeyError, TypeError, AttributeError):
            # a bad file must not stop the boot; set it aside so the owner can recover it
            path.replace(path.with_name(f"{path.name}.corrupt-{int(time.time())}"))
            self._items = {}

    async def all(self) -> tuple[ScheduledAction, ...]:
        return tuple(sorted(self._items.values(), key=lambda a: a.at))

    async def put(self, action: ScheduledAction) -> None:
        self._items[action.id] = action
        await self._save()

    async def remove(self, action_id: str) -> None:
        if self._items.pop(action_id, None) is None:
            raise ActionNotFoundError(f"Unknown action: {action_id!r}")
        await self._save()

    async def _save(self) -> None:
        text = json.dumps([_encode(a) for a in self._items.values()], ensure_ascii=False)
        async with self._lock:
            await asyncio.to_thread(self._write, text)

    def _write(self, text: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self._path)
