from __future__ import annotations

from abc import ABC, abstractmethod


class PushPort(ABC):
    """A notification on the owner's phone, for when the voice device is not around."""

    @abstractmethod
    async def send(self, title: str, body: str, priority: str, link: str | None = None) -> bool:
        """`priority` is `default` or `urgent`. Never raises: returns False if not delivered.

        `link` is what a tap opens: `document:<id>`, `agenda`, `system`, `ring` (find
        the phone), or None (home)."""
