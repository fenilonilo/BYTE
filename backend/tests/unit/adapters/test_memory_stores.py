from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_memory_store import JsonMemoryStore
from app.adapters.memory.in_memory_memory_store import InMemoryMemoryStore
from tests.contracts.memory_store_contract import MemoryStoreContract, fact

if TYPE_CHECKING:
    from pathlib import Path


class TestInMemoryMemoryStore(MemoryStoreContract):
    def make(self) -> InMemoryMemoryStore:
        return InMemoryMemoryStore()


class TestJsonMemoryStore(MemoryStoreContract):
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path: Path) -> None:
        self.path = tmp_path / "data" / "memory.json"

    def make(self) -> JsonMemoryStore:
        return JsonMemoryStore(self.path)

    async def test_survives_a_restart(self) -> None:
        await self.make().put(fact("a"))
        assert [f.id for f in await self.make().all()] == ["a"]

    async def test_corrupt_file_is_set_aside_and_store_starts_empty(self) -> None:
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        assert await self.make().all() == ()
        (aside,) = self.path.parent.glob(f"{self.path.name}.corrupt-*")
        assert aside.read_text(encoding="utf-8") == "{not json"
