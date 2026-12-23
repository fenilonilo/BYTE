from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from app.domain.parcels import Attribution, Parcel, Sighting


class ParcelSourcePort(ABC):
    """Somewhere that knows about the owner's orders."""

    name: str
    attribution: ClassVar[Attribution | None] = None
    follows_codes: ClassVar[bool] = True  # brings news of a tracking code by itself

    @abstractmethod
    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        """What it sees now; `parcels` is what is listed. Cannot look -> ParcelSourceError."""


class ParcelLinkPort(ParcelSourcePort):
    """A source that reads the pages the owner links to."""

    follows_codes: ClassVar[bool] = False

    @abstractmethod
    async def probe(self, url: str) -> str:
        """One reading, when the link is added: "" when readable, else why not, in pt-BR.
        A link that must not be opened -> UnsafeUrlError."""


class ParcelStorePort(ABC):
    """The one list, in the order the parcels were first stored."""

    @abstractmethod
    async def all(self) -> tuple[Parcel, ...]:
        """Unreadable -> ParcelStoreError."""

    @abstractmethod
    async def put(self, parcel: Parcel) -> None:
        """Adds it, or replaces the one with its id in place. Cannot keep it -> ParcelStoreError."""

    @abstractmethod
    async def remove(self, parcel_id: str) -> None:
        """Unknown id -> ParcelNotFoundError."""
