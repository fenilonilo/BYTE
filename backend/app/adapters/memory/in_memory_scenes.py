from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import SceneError
from app.domain.scenes import check_scene
from app.ports.scenes import ScenesPort

if TYPE_CHECKING:
    from app.domain.scenes import Scene


class InMemoryScenes(ScenesPort):
    def __init__(self) -> None:
        self._items: dict[str, Scene] = {}

    async def all(self) -> tuple[Scene, ...]:
        return tuple(self._items.values())

    async def put(self, scene: Scene) -> None:
        check_scene(scene)
        self._items[scene.name] = scene

    async def remove(self, name: str) -> None:
        if self._items.pop(name, None) is None:
            raise SceneError(f"cena desconhecida: {name!r}")
