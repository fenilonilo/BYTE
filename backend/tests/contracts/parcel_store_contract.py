from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import ParcelNotFoundError
from app.domain.parcels import Parcel, ParcelStatus

if TYPE_CHECKING:
    from app.ports.parcels import ParcelStorePort

AT = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)


def parcel(pid: str = "a", **changes: object) -> Parcel:
    base = Parcel(pid, updated=AT, product="Fone de ouvido, ação", code="AB123456789BR")
    return replace(base, **changes)  # type: ignore[arg-type]


class ParcelStoreContract(ABC):
    """Every ParcelStorePort adapter must pass this. `make()` returns an empty store."""

    @abstractmethod
    def make(self) -> ParcelStorePort: ...

    async def test_round_trips_every_field(self) -> None:
        full = parcel(
            store="amazon",
            order="701-1",
            url="https://x.test/1",
            status=ParcelStatus.ENTREGUE,
            eta=date(2026, 12, 24),
            delivered_at=AT,
            announced=frozenset({"out", "delivered"}),
            sources=frozenset({"manual", "gmail"}),
            label="presente",
            note="aguardando retirada",
            removed_at=AT,
        )
        store = self.make()
        await store.put(full)
        assert await store.all() == (full,)

    async def test_put_replaces_and_keeps_the_position(self) -> None:
        store = self.make()
        await store.put(parcel("a"))
        await store.put(parcel("b"))
        await store.put(parcel("a", label="novo"))
        assert [p.id for p in await store.all()] == ["a", "b"]
        assert (await store.all())[0].label == "novo"

    async def test_remove(self) -> None:
        store = self.make()
        await store.put(parcel("a"))
        await store.put(parcel("b"))
        await store.remove("a")
        assert [p.id for p in await store.all()] == ["b"]

    async def test_remove_unknown_raises(self) -> None:
        with pytest.raises(ParcelNotFoundError):
            await self.make().remove("nope")
