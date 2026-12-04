from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import ListError

if TYPE_CHECKING:
    from app.ports.lists import TaskListsPort


class ListsContract(ABC):
    """Every TaskListsPort adapter must pass this. `make()` returns lists "compras" and
    "tarefas", both empty."""

    @abstractmethod
    def make(self) -> TaskListsPort: ...

    async def test_lists_are_named(self) -> None:
        assert await self.make().lists() == ("compras", "tarefas")

    async def test_add_then_items_keeps_order(self) -> None:
        port = self.make()
        await port.add("compras", "leite")
        await port.add("compras", "café")
        assert [i.title for i in await port.items("compras")] == ["leite", "café"]
        assert await port.items("tarefas") == ()

    async def test_complete_hides_the_item(self) -> None:
        port = self.make()
        milk = await port.add("compras", "leite")
        await port.add("compras", "café")
        await port.complete("compras", milk.id)
        assert [i.title for i in await port.items("compras")] == ["café"]

    async def test_unknown_list_raises(self) -> None:
        port = self.make()
        for call in (
            port.items("nope"),
            port.add("nope", "x"),
            port.complete("nope", "i1"),
        ):
            with pytest.raises(ListError):
                await call
