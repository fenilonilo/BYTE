from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import SceneError
from app.domain.scenes import Scene, SceneStep

if TYPE_CHECKING:
    from app.ports.scenes import ScenesPort


def scene(name: str = "boa noite", tool: str = "set_light") -> Scene:
    return Scene(name, (SceneStep(tool, {"name": "sala", "power": False}),))


class ScenesContract(ABC):
    """Every ScenesPort adapter must pass this. `make()` returns an empty store."""

    @abstractmethod
    def make(self) -> ScenesPort: ...

    async def test_empty_at_first(self) -> None:
        assert await self.make().all() == ()

    async def test_round_trip_keeps_order(self) -> None:
        store = self.make()
        await store.put(scene("b"))
        await store.put(scene("a"))
        assert await store.all() == (scene("b"), scene("a"))

    async def test_put_same_name_replaces(self) -> None:
        store = self.make()
        await store.put(scene())
        await store.put(Scene("boa noite", (SceneStep("control_music", {"action": "pause"}),)))
        (saved,) = await store.all()
        assert saved.steps[0].tool == "control_music"

    async def test_remove(self) -> None:
        store = self.make()
        await store.put(scene())
        await store.remove("boa noite")
        assert await store.all() == ()

    async def test_remove_unknown_raises(self) -> None:
        with pytest.raises(SceneError):
            await self.make().remove("nope")

    async def test_rejects_a_tool_outside_the_allowlist(self) -> None:
        with pytest.raises(SceneError):
            await self.make().put(scene(tool="delete_event"))

    async def test_rejects_an_empty_scene(self) -> None:
        with pytest.raises(SceneError):
            await self.make().put(Scene("vazia", ()))
