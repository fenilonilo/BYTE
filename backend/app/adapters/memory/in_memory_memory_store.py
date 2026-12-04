from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import MemoryNotFoundError
from app.ports.memory import MemoryStorePort

if TYPE_CHECKING:
    from app.domain.memory import MemoryFact


class InMemoryMemoryStore(MemoryStorePort):
    def __init__(self) -> None:
        self._items: dict[str, MemoryFact] = {}

    async def all(self) -> tuple[MemoryFact, ...]:
        return tuple(sorted(self._items.values(), key=lambda f: f.created_at))

    async def put(self, fact: MemoryFact) -> None:
        self._items[fact.id] = fact

    async def remove(self, fact_id: str) -> None:
        if self._items.pop(fact_id, None) is None:
            raise MemoryNotFoundError(f"Unknown memory: {fact_id!r}")
