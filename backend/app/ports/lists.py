from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.lists import ListItem


class TaskListsPort(ABC):
    """Shopping and to-do lists, kept where the owner can edit them from the phone."""

    @abstractmethod
    async def lists(self) -> tuple[str, ...]:
        """Titles of every list."""

    @abstractmethod
    async def items(self, list_title: str) -> tuple[ListItem, ...]:
        """Open items. Unknown exact title -> ListError."""

    @abstractmethod
    async def add(self, list_title: str, title: str) -> ListItem:
        """Append an item. Unknown exact title -> ListError."""

    @abstractmethod
    async def complete(self, list_title: str, item_id: str) -> None:
        """Mark the item done. Unknown list or item -> ListError."""
