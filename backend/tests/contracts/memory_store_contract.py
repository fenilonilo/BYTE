from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import MemoryNotFoundError
from app.domain.memory import MemoryFact

if TYPE_CHECKING:
    from app.ports.memory import MemoryStorePort

AT = datetime(2026, 10, 21, 9, 0, tzinfo=UTC)


def fact(fid: str, at: datetime = AT, text: str = "prefere o ar em 23") -> MemoryFact:
    return MemoryFact(fid, text, at)


class MemoryStoreContract(ABC):
    """Every MemoryStorePort adapter must pass this. `make()` returns an empty store."""

    @abstractmethod
    def make(self) -> MemoryStorePort: ...

    async def test_put_then_all_oldest_first(self) -> None:
        store = self.make()
        await store.put(fact("b", AT + timedelta(hours=1)))
        await store.put(fact("a"))
        assert [f.id for f in await store.all()] == ["a", "b"]

    async def test_put_same_id_replaces(self) -> None:
        store = self.make()
        await store.put(fact("a", text="velho"))
        await store.put(fact("a", text="novo"))
        assert [f.text for f in await store.all()] == ["novo"]

    async def test_round_trips_every_field(self) -> None:
        store = self.make()
        await store.put(fact("a"))
        assert await store.all() == (fact("a"),)

    async def test_remove(self) -> None:
        store = self.make()
        await store.put(fact("a"))
        await store.remove("a")
        assert await store.all() == ()

    async def test_remove_unknown_raises(self) -> None:
        with pytest.raises(MemoryNotFoundError):
            await self.make().remove("nope")
