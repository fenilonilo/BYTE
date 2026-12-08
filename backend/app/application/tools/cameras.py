from __future__ import annotations

from typing import TYPE_CHECKING, cast

from app.application.tool import Tool
from app.application.tools.args import object_schema, opt_str, str_arg
from app.domain.camera import DIRECTIONS, ptz_vector
from app.domain.exceptions import (
    CameraUnavailableError,
    LiveVideoUnavailableError,
    ToolArgumentError,
    UnknownCameraError,
)
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from app.application.camera_hub import CameraHub
    from app.application.camera_live import CameraLive
    from app.domain.camera import ViewQuality

SEGMENT = "cameras"
QUALITIES = ("auto", "hd", "sd")
AMOUNTS = {"pouco": 0.5, "muito": 1.5}


def _unknown(names: tuple[str, ...]) -> str:
    return "Câmera desconhecida. Disponíveis: " + ", ".join(names)


def _unavailable(name: str) -> str:
    return f"Câmera {name} indisponível agora."


def _choice(args: Mapping[str, object], name: str, allowed: tuple[str, ...], default: str) -> str:
    value = opt_str(args, name) or default
    if value not in allowed:
        raise ToolArgumentError(f"argumento {name!r} deve ser um de: {', '.join(allowed)}")
    return value


class CameraSnapshot(Tool):
    spec = ToolSpec(
        name="camera_snapshot",
        description=(
            "Mostra no painel uma imagem parada de uma câmera da casa, pelo nome. Só leitura."
        ),
        parameters=object_schema({"camera": ("string", "Nome da câmera.")}),
        segment=SEGMENT,
    )

    def __init__(self, hub: CameraHub) -> None:
        self._hub = hub

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        name = str_arg(args, "camera")
        try:
            await self._hub.snapshot(name)
        except UnknownCameraError:
            return _unknown(self._hub.names())
        except CameraUnavailableError:
            return _unavailable(name)
        return f"Snapshot de {name} no painel."


class OpenCameraLive(Tool):
    spec = ToolSpec(
        name="open_camera_live",
        description=(
            "Abre o vídeo ao vivo de uma câmera da casa no painel e no app, pelo nome. "
            "Só uma câmera ao vivo por vez; abrir outra troca."
        ),
        parameters=object_schema(
            {
                "camera": ("string", "Nome da câmera."),
                "quality": ("string", "auto (padrão), hd ou sd (leve)."),
            },
            required=["camera"],
        ),
        segment=SEGMENT,
    )

    def __init__(self, live: CameraLive) -> None:
        self._live = live

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        name = str_arg(args, "camera")
        quality = cast("ViewQuality", _choice(args, "quality", QUALITIES, "auto"))
        try:
            await self._live.open(name, quality)
        except UnknownCameraError:
            return _unknown(self._live.names())
        return f"Abrindo {name} ao vivo."


class CloseCameraLive(Tool):
    spec = ToolSpec(
        name="close_camera_live",
        description="Fecha o vídeo ao vivo da câmera aberta no painel e no app.",
        parameters=object_schema({}),
        segment=SEGMENT,
    )

    def __init__(self, live: CameraLive) -> None:
        self._live = live

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        await self._live.close()
        return "Câmera fechada."


class MoveCamera(Tool):
    spec = ToolSpec(
        name="move_camera",
        description="Gira ou dá zoom numa câmera da casa, pelo nome, e para sozinha.",
        parameters=object_schema(
            {
                "camera": ("string", "Nome da câmera."),
                "direction": ("string", "esquerda, direita, cima, baixo, zoom_in ou zoom_out."),
                "amount": ("string", "pouco (padrão) ou muito."),
            },
            required=["camera", "direction"],
        ),
        segment=SEGMENT,
    )

    def __init__(self, hub: CameraHub, sleep: Callable[[float], Awaitable[None]]) -> None:
        self._hub = hub
        self._sleep = sleep

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        name = str_arg(args, "camera")
        direction = _choice(args, "direction", tuple(DIRECTIONS), "")
        seconds = AMOUNTS[_choice(args, "amount", tuple(AMOUNTS), "pouco")]
        try:
            await self._hub.move(name, *ptz_vector(direction))
            try:
                await self._sleep(seconds)
            finally:
                await self._hub.move(name, 0.0, 0.0, 0.0)
        except UnknownCameraError:
            return _unknown(self._hub.names())
        except (CameraUnavailableError, LiveVideoUnavailableError):
            return _unavailable(name)
        return f"{name} movida para {direction}."
