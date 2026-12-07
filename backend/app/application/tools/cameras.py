from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema, str_arg
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.camera_hub import CameraHub

SEGMENT = "cameras"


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
            return "Câmera desconhecida. Disponíveis: " + ", ".join(self._hub.names())
        except CameraUnavailableError:
            return f"Câmera {name} indisponível agora."
        return f"Snapshot de {name} no painel."
