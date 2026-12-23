from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_parcels import JsonParcelStore
from app.adapters.memory.in_memory_parcels import InMemoryParcelStore
from app.domain.exceptions import ParcelStoreError
from tests.contracts.parcel_store_contract import ParcelStoreContract, parcel

if TYPE_CHECKING:
    from pathlib import Path

    from app.ports.parcels import ParcelStorePort

pytestmark = pytest.mark.unit


class TestInMemoryParcels(ParcelStoreContract):
    def make(self) -> ParcelStorePort:
        return InMemoryParcelStore()


class TestJsonParcels(ParcelStoreContract):
    @pytest.fixture(autouse=True)
    def _path(self, tmp_path: Path) -> None:
        self.path = tmp_path / "data" / "parcels.json"

    def make(self) -> ParcelStorePort:
        return JsonParcelStore(self.path)

    async def test_the_file_is_private_and_survives_a_restart(self) -> None:
        await self.make().put(parcel())
        assert self.path.stat().st_mode & 0o777 == 0o600
        assert await self.make().all() == (parcel(),)

    @pytest.mark.parametrize("content", ["{", "{}", '[{"id": "x"}]'])
    async def test_an_unreadable_file_is_never_written_over(self, content: str) -> None:
        self.path.parent.mkdir()
        self.path.write_text(content, encoding="utf-8")
        store = self.make()
        for call in (store.all(), store.put(parcel()), store.remove("a")):
            with pytest.raises(ParcelStoreError):
                await call
        assert self.path.read_text(encoding="utf-8") == content
