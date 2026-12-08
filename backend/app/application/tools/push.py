from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema, str_arg
from app.domain.exceptions import PushError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.ports.push import PushPort

MAX_TEXT = 500


class NotifyPhone(Tool):
    spec = ToolSpec(
        name="notify_phone",
        description="Manda um texto curto como notificação para o celular do dono.",
        parameters=object_schema({"text": ("string", "O texto da notificação.")}),
        segment="agenda",
    )

    def __init__(self, push: PushPort) -> None:
        self._push = push

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        if not await self._push.send("Byte", str_arg(args, "text")[:MAX_TEXT], "default"):
            raise PushError("não consegui enviar para o celular")
        return "enviado"
