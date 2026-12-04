from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import ActionNotFoundError
from app.ports.actions import ActionStorePort

if TYPE_CHECKING:
    from app.domain.actions import ScheduledAction


class InMemoryActions(ActionStorePort):
    def __init__(self) -> None:
        self._items: dict[str, ScheduledAction] = {}

    async def all(self) -> tuple[ScheduledAction, ...]:
        return tuple(sorted(self._items.values(), key=lambda a: a.at))

    async def put(self, action: ScheduledAction) -> None:
        self._items[action.id] = action

    async def remove(self, action_id: str) -> None:
        if self._items.pop(action_id, None) is None:
            raise ActionNotFoundError(f"Unknown action: {action_id!r}")
