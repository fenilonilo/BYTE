from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.domain.actions import Repeat, ScheduledAction
from app.domain.exceptions import ActionNotFoundError

if TYPE_CHECKING:
    from app.ports.actions import ActionStorePort

AT = datetime(2026, 10, 21, 9, 0, tzinfo=UTC)


def action(aid: str, at: datetime = AT, repeat: Repeat = Repeat.NONE) -> ScheduledAction:
    return ScheduledAction(aid, "set_light", {"name": "sala", "power": False}, at, "luz", repeat)


class ActionStoreContract(ABC):
    """Every ActionStorePort adapter must pass this. `make()` returns an empty store."""

    @abstractmethod
    def make(self) -> ActionStorePort: ...

    async def test_empty_at_first(self) -> None:
        assert await self.make().all() == ()

    async def test_put_then_all_sorted_by_time(self) -> None:
        store = self.make()
        await store.put(action("b", AT + timedelta(hours=1)))
        await store.put(action("a", AT, Repeat.WEEKDAYS))
        assert [a.id for a in await store.all()] == ["a", "b"]
        assert (await store.all())[0].repeat is Repeat.WEEKDAYS

    async def test_put_same_id_replaces(self) -> None:
        store = self.make()
        await store.put(action("a"))
        await store.put(action("a", AT + timedelta(days=1)))
        (saved,) = await store.all()
        assert saved.at == AT + timedelta(days=1)

    async def test_remove(self) -> None:
        store = self.make()
        await store.put(action("a"))
        await store.remove("a")
        assert await store.all() == ()

    async def test_remove_unknown_raises(self) -> None:
        with pytest.raises(ActionNotFoundError):
            await self.make().remove("nope")
