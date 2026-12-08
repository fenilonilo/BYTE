from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_actions import JsonActionStore
from app.adapters.memory.in_memory_actions import InMemoryActions
from tests.contracts.action_store_contract import ActionStoreContract, action

if TYPE_CHECKING:
    from pathlib import Path


class TestInMemoryActions(ActionStoreContract):
    def make(self) -> InMemoryActions:
        return InMemoryActions()


class TestJsonActionStore(ActionStoreContract):
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path: Path) -> None:
        self.path = tmp_path / "data" / "actions.json"

    def make(self) -> JsonActionStore:
        return JsonActionStore(self.path)

    async def test_survives_a_restart(self) -> None:
        await self.make().put(action("a"))
        assert await self.make().all() == (action("a"),)

    async def test_leaves_no_temp_file(self) -> None:
        await self.make().put(action("a"))
        assert [p.name for p in self.path.parent.iterdir()] == ["actions.json"]

    @pytest.mark.parametrize("text", ["{not json", "[1]", '[{"id": "a"}]'])
    async def test_corrupt_file_is_set_aside(self, text: str) -> None:
        self.path.parent.mkdir(parents=True)
        self.path.write_text(text, encoding="utf-8")
        assert await self.make().all() == ()
        (aside,) = self.path.parent.glob("actions.json.corrupt-*")
        assert aside.read_text(encoding="utf-8") == text
