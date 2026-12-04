from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app.domain.exceptions import ListError
from app.domain.lists import ListItem
from app.ports.lists import TaskListsPort

if TYPE_CHECKING:
    from collections.abc import Sequence


class InMemoryLists(TaskListsPort):
    def __init__(self, titles: Sequence[str] = ("compras", "tarefas")) -> None:
        self._items: dict[str, list[ListItem]] = {t: [] for t in titles}
        self._seq = 0

    def _list(self, title: str) -> list[ListItem]:
        if title not in self._items:
            raise ListError(f"lista desconhecida: {title!r}")
        return self._items[title]

    async def lists(self) -> tuple[str, ...]:
        return tuple(self._items)

    async def items(self, list_title: str) -> tuple[ListItem, ...]:
        return tuple(i for i in self._list(list_title) if not i.done)

    async def add(self, list_title: str, title: str) -> ListItem:
        self._seq += 1
        item = ListItem(f"i{self._seq}", title)
        self._list(list_title).append(item)
        return item

    async def complete(self, list_title: str, item_id: str) -> None:
        items = self._list(list_title)
        for n, item in enumerate(items):
            if item.id == item_id and not item.done:
                items[n] = replace(item, done=True)
                return
        raise ListError(f"item desconhecido: {item_id!r}")
