from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import ParcelNotFoundError
from app.ports.parcels import ParcelStorePort

if TYPE_CHECKING:
    from app.domain.parcels import Parcel


class InMemoryParcelStore(ParcelStorePort):
    def __init__(self) -> None:
        self._items: dict[str, Parcel] = {}

    async def all(self) -> tuple[Parcel, ...]:
        return tuple(self._items.values())

    async def put(self, parcel: Parcel) -> None:
        self._items[parcel.id] = parcel

    async def remove(self, parcel_id: str) -> None:
        if self._items.pop(parcel_id, None) is None:
            raise ParcelNotFoundError(f"Unknown parcel: {parcel_id!r}")
