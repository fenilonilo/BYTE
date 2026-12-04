from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_scenes import JsonScenes
from app.adapters.memory.in_memory_scenes import InMemoryScenes
from app.domain.exceptions import ConfigError
from tests.contracts.scenes_contract import ScenesContract, scene

if TYPE_CHECKING:
    from pathlib import Path


class TestInMemoryScenes(ScenesContract):
    def make(self) -> InMemoryScenes:
        return InMemoryScenes()


class TestJsonScenes(ScenesContract):
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path: Path) -> None:
        self.path = tmp_path / "data" / "scenes.json"

    def make(self) -> JsonScenes:
        return JsonScenes(self.path)

    async def test_survives_a_restart(self) -> None:
        await self.make().put(scene())
        assert await self.make().all() == (scene(),)

    async def test_picks_up_hand_edits_without_restart(self) -> None:
        store = self.make()
        await store.put(scene("a"))
        self.path.write_text('{"b": [{"tool": "set_light", "args": {}}]}', encoding="utf-8")
        assert [s.name for s in await store.all()] == ["b"]

    async def test_leaves_no_temp_file(self) -> None:
        await self.make().put(scene())
        assert [p.name for p in self.path.parent.iterdir()] == ["scenes.json"]

    async def test_corrupt_file_is_a_config_error(self) -> None:
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ConfigError, match="scenes"):
            await self.make().all()
