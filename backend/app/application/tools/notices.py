from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import opt_enum
from app.domain.exceptions import ToolArgumentError
from app.domain.reminders import spoken_time
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.focus import Focus
    from app.application.notice_desk import NoticeDesk

MUTE_DAYS = 30


class QuietMode(StrEnum):
    QUIET = "quieto"
    NORMAL = "normal"
    LESS = "menos"


class Quiet(Tool):
    spec = ToolSpec(
        name="quiet",
        description="Seus avisos: quieto (até as 5h), normal, ou menos do último assunto.",
        parameters={
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": [m.value for m in QuietMode]}},
            "required": ["mode"],
            "additionalProperties": False,
        },
        segment="agenda",
    )

    def __init__(self, desk: NoticeDesk, focus: Focus | None = None) -> None:
        self._desk = desk
        self._focus = focus

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        mode = opt_enum(args, "mode", QuietMode)
        if mode is None:
            raise ToolArgumentError("argumento 'mode' ausente")
        if mode is QuietMode.QUIET:
            await self._desk.quiet_today(True)
            return "Certo, fico quieto até as 5."
        if mode is QuietMode.NORMAL:
            focused = self._focus is not None and await self._focus.stop()
            waiting = await self._desk.quiet_today(False)
            hint = " Segurei alguns avisos: pergunte se tem algo que você deva saber."
            end = self._desk.quiet_hours_end()
            ended = "O foco acabou" if focused else "O dia quieto acabou"
            reply = (
                "Pode deixar, voltei a falar."
                if end is None
                else f"{ended}, mas o horário de silêncio segue até {spoken_time(end)}."
            )
            return reply + (hint if waiting else "")
        kind = await self._desk.last_kind()
        if kind is None:
            return "Ainda não puxei nenhum assunto por conta própria."
        await self._desk.mute(kind, MUTE_DAYS)
        return f"Certo, não falo mais disso por {MUTE_DAYS} dias."
