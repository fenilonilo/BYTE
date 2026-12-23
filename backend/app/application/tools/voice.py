from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.owner_filter import outcome_text
from app.application.tool import Tool
from app.application.tools.args import object_schema, opt_bool
from app.domain.exceptions import ToolArgumentError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.owner_filter import OwnerFilter


class SetOwnerFilter(Tool):
    spec = ToolSpec(
        name="set_owner_filter",
        description="Só o dono pode chamar o Byte por voz (true) ou qualquer pessoa (false).",
        parameters=object_schema({"on": ("boolean", "true: só o dono.")}),
        segment="home",
    )

    def __init__(self, owner: OwnerFilter) -> None:
        self._owner = owner

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        on = opt_bool(args, "on")
        if on is None:
            raise ToolArgumentError("argumento 'on' ausente ou inválido")
        return outcome_text(await self._owner.set(on), on)
