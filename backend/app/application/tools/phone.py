from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.ports.push import PushPort


class FindPhone(Tool):
    spec = ToolSpec(
        name="find_phone",
        description="Manda um alerta urgente para achar o celular do dono.",
        parameters=object_schema({}),
        segment="home",
    )

    def __init__(self, push: PushPort) -> None:
        self._push = push

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        if not await self._push.send("Byte", "Procurando o celular.", "urgent", "ring"):
            return "Nenhum celular recebeu o alerta; confira se há um cadastrado no Byte."
        return "Mandei o alerta para o celular."
