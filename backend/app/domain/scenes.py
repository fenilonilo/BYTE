from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.domain.exceptions import SceneError

if TYPE_CHECKING:
    from collections.abc import Mapping

SCENE_TOOLS = frozenset(
    {
        "set_light",
        "set_climate",
        "control_music",
        "play_music",
        "queue_music",
        "show_weather",
        "say",
    }
)


@dataclass(frozen=True, slots=True)
class SceneStep:
    tool: str
    args: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Scene:
    name: str
    steps: tuple[SceneStep, ...]


def check_scene(scene: Scene) -> None:
    """Raises SceneError for a nameless or empty scene, or a step outside the allowlist."""
    if not scene.name.strip():
        raise SceneError("cena sem nome")
    if not scene.steps:
        raise SceneError("cena sem passos")
    for step in scene.steps:
        if step.tool not in SCENE_TOOLS:
            raise SceneError(f"passo não permitido em cenas: {step.tool}")
