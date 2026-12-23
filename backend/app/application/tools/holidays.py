from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import date_arg, opt_bool, opt_enum, same, str_arg
from app.domain.briefing import date_words
from app.domain.exceptions import ToolArgumentError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.application.holiday_calendar import HolidayCalendar

AHEAD_DAYS = 365
LISTED = 6
MAX_NAME = 80


class HolidayAction(StrEnum):
    LIST = "listar"
    TEACH = "ensinar"
    FORGET = "esquecer"


class Holidays(Tool):
    spec = ToolSpec(
        name="holidays",
        description="Feriados: listar os próximos, ensinar um local ou esquecer um ensinado.",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": [a.value for a in HolidayAction]},
                "date": {"type": "string", "description": "AAAA-MM-DD, para ensinar."},
                "name": {"type": "string", "description": "Nome, para ensinar ou esquecer."},
                "yearly": {"type": "boolean", "description": "Repete todo ano."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        segment="agenda",
    )

    def __init__(self, calendar: HolidayCalendar, clock: Callable[[], datetime]) -> None:
        self._calendar = calendar
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        action = opt_enum(args, "action", HolidayAction)
        if action is None:
            raise ToolArgumentError("argumento 'action' ausente")
        if action is HolidayAction.LIST:
            return await self._list()
        name = str_arg(args, "name")
        if len(name) > MAX_NAME:
            raise ToolArgumentError("nome longo demais")
        if action is HolidayAction.FORGET:
            return await self._forget(name)
        day = date_arg(args, "date")
        yearly = opt_bool(args, "yearly") or False
        if not yearly and day < self._clock().date():
            raise ToolArgumentError("essa data já passou")
        await self._calendar.teach(day, name, yearly)
        return f"Anotado: {name}, {date_words(day)}{', todo ano' if yearly else ''}."

    async def _list(self) -> str:
        found = await self._calendar.upcoming(AHEAD_DAYS)
        if not found:
            return "Não sei de nenhum feriado pela frente."
        shown = "; ".join(f"{h.name}, {date_words(h.day)}" for h in found[:LISTED])
        return f"Próximos feriados: {shown}."

    async def _forget(self, name: str) -> str:
        if await self._calendar.forget(name):
            return f"Esqueci o feriado {name}."
        for holiday in await self._calendar.upcoming(AHEAD_DAYS):
            if same(holiday.name, name):
                return f"{holiday.name} é feriado nacional: só esqueço os que você me ensinou."
        return f"Não conheço um feriado local chamado {name}."
