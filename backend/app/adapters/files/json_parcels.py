from __future__ import annotations

import asyncio
import json
import os
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from app.domain.exceptions import ParcelNotFoundError, ParcelStoreError
from app.domain.parcels import Parcel, ParcelStatus
from app.ports.parcels import ParcelStorePort

if TYPE_CHECKING:
    from pathlib import Path

_UNREADABLE = "não consegui ler as encomendas; não mexi em nada para não perder o que já existe"


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _when(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _encode(p: Parcel) -> dict[str, object]:
    return {
        "id": p.id,
        "updated": p.updated.isoformat(),
        "store": p.store,
        "product": p.product,
        "order": p.order,
        "code": p.code,
        "url": p.url,
        "status": p.status.value,
        "eta": _iso(p.eta),
        "delivered_at": _iso(p.delivered_at),
        "announced": sorted(p.announced),
        "sources": sorted(p.sources),
        "label": p.label,
        "note": p.note,
        "removed_at": _iso(p.removed_at),
    }


def _decode(raw: dict[str, Any]) -> Parcel:
    eta = raw["eta"]
    return Parcel(
        id=raw["id"],
        updated=datetime.fromisoformat(raw["updated"]),
        store=raw["store"],
        product=raw["product"],
        order=raw["order"],
        code=raw["code"],
        url=raw["url"],
        status=ParcelStatus(raw["status"]),
        eta=None if eta is None else date.fromisoformat(eta),
        delivered_at=_when(raw["delivered_at"]),
        announced=frozenset(raw["announced"]),
        sources=frozenset(raw["sources"]),
        label=raw["label"],
        note=raw["note"],
        removed_at=_when(raw["removed_at"]),
    )


class JsonParcelStore(ParcelStorePort):
    """One private JSON file, replaced atomically. One that cannot be read is never written over."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    async def all(self) -> tuple[Parcel, ...]:
        async with self._lock:
            return tuple((await asyncio.to_thread(self._read)).values())

    async def put(self, parcel: Parcel) -> None:
        async with self._lock:
            await asyncio.to_thread(self._put, parcel)

    async def remove(self, parcel_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._remove, parcel_id)

    def _put(self, parcel: Parcel) -> None:
        items = self._read()
        items[parcel.id] = parcel
        self._write(items)

    def _remove(self, parcel_id: str) -> None:
        items = self._read()
        if items.pop(parcel_id, None) is None:
            raise ParcelNotFoundError(f"Unknown parcel: {parcel_id!r}")
        self._write(items)

    def _read(self) -> dict[str, Parcel]:
        try:
            raw: object = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise TypeError
            return {p.id: p for p in map(_decode, raw)}  # pyright: ignore[reportUnknownArgumentType]
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ParcelStoreError(_UNREADABLE) from exc

    def _write(self, items: dict[str, Parcel]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump([_encode(p) for p in items.values()], file, ensure_ascii=False)
            os.replace(tmp, self._path)
        except OSError as exc:
            raise ParcelStoreError("não consegui gravar as encomendas") from exc
