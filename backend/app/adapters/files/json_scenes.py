from __future__ import annotations

import asyncio
import json
import os
from typing import TYPE_CHECKING, Any

from app.domain.exceptions import ConfigError, SceneError
from app.domain.scenes import Scene, SceneStep, check_scene
from app.ports.scenes import ScenesPort

if TYPE_CHECKING:
    from pathlib import Path


class JsonScenes(ScenesPort):
    """`{name: [{tool, args}]}` in one JSON file, read on every call so edits apply at once."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    async def all(self) -> tuple[Scene, ...]:
        return await asyncio.to_thread(self._read)

    async def put(self, scene: Scene) -> None:
        check_scene(scene)
        async with self._lock:
            await asyncio.to_thread(self._update, scene, None)

    async def remove(self, name: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._update, None, name)

    def _read(self) -> tuple[Scene, ...]:
        if not self._path.exists():
            return ()
        try:
            raw: dict[str, list[dict[str, Any]]] = json.loads(
                self._path.read_text(encoding="utf-8")
            )
            return tuple(
                Scene(name, tuple(SceneStep(s["tool"], dict(s["args"])) for s in steps))
                for name, steps in raw.items()
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ConfigError(f"unreadable scenes file: {self._path}") from exc

    def _update(self, put: Scene | None, remove: str | None) -> None:
        scenes = {s.name: s for s in self._read()}
        if put is not None:
            scenes[put.name] = put
        elif scenes.pop(remove or "", None) is None:
            raise SceneError(f"cena desconhecida: {remove!r}")
        raw = {
            s.name: [{"tool": st.tool, "args": dict(st.args)} for st in s.steps]
            for s in scenes.values()
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)
