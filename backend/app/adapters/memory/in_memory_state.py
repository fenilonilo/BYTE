from __future__ import annotations

import json
from typing import TYPE_CHECKING

from app.ports.state import StatePort, checked_key

if TYPE_CHECKING:
    from collections.abc import Mapping


class InMemoryState(StatePort):
    def __init__(self) -> None:
        self._items: dict[str, str] = {}

    async def read(self, key: str) -> dict[str, object]:
        return json.loads(self._items.get(checked_key(key), "{}"))

    async def write(self, key: str, value: Mapping[str, object]) -> None:
        self._items[checked_key(key)] = json.dumps(dict(value))
