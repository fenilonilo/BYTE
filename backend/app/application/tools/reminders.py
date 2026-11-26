from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import (
    datetime_arg,
    matches,
    object_schema,
    opt_enum,
    opt_str,
    str_arg,
)
from app.domain.exceptions import ReminderNotFoundError, ToolArgumentError
from app.domain.reminders import Reminder, ReminderKind
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.ports.reminders import ReminderStorePort


def _local(at: datetime, now: datetime) -> datetime:
    return at.astimezone(now.tzinfo)


class CreateReminder(Tool):
    spec = ToolSpec(
        name="create_reminder",
        description="Cria um lembrete (falado uma vez) ou alarme (toca até o usuário parar).",
        parameters=object_schema(
            {
                "text": ("string", "O que lembrar, curto."),
                "at": ("string", "Quando, ISO 8601."),
                "kind": ("string", "lembrete ou alarme."),
            }
        ),
        segment="agenda",
    )

    def __init__(self, store: ReminderStorePort, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        now = self._clock()
        at = datetime_arg(args, "at")
        if at.tzinfo is None:
            at = at.replace(tzinfo=now.tzinfo)
        if at <= now:
            raise ToolArgumentError("esse horário já passou")
        kind = opt_enum(args, "kind", ReminderKind)
        if kind is None:
            raise ToolArgumentError("argumento 'kind' ausente")
        rid = hashlib.sha256(key.encode()).hexdigest()[:6]
        await self._store.put(Reminder(rid, str_arg(args, "text"), at, kind))
        return f"{kind} {_local(at, now):%d/%m %H:%M}"


class ListReminders(Tool):
    spec = ToolSpec(
        name="list_reminders",
        description="Lista lembretes e alarmes pendentes.",
        parameters=object_schema({}),
        segment="agenda",
    )

    def __init__(self, store: ReminderStorePort, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        now = self._clock()
        lines = [
            f"{_local(r.at, now):%d/%m %H:%M} {r.kind} {r.text}"
            for r in await self._store.all()
            if not r.is_calendar
        ]
        return "; ".join(lines) or "nenhum lembrete"


class CancelReminder(Tool):
    spec = ToolSpec(
        name="cancel_reminder",
        description="Cancela um lembrete ou alarme pelo assunto.",
        parameters=object_schema(
            {
                "text": ("string", "Assunto do lembrete como o usuário disse, ex.: remédio."),
                "time": ("string", "Hora HH:MM, só para desempatar dois de mesmo assunto."),
            },
            required=["text"],
        ),
        segment="agenda",
    )

    def __init__(self, store: ReminderStorePort, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        rid = opt_str(args, "id")  # the panel cancels the reminder it shows by id
        if rid is not None:
            await self._store.remove(rid)
            return f"{rid} cancelado"
        reminder = await self._find(str_arg(args, "text"), opt_str(args, "time"))
        await self._store.remove(reminder.id)
        return f"cancelado: {reminder.text}"

    async def _find(self, text: str, time: str | None) -> Reminder:
        now = self._clock()
        found = [
            r
            for r in await self._store.all()
            if not r.is_calendar
            and matches(text, r.text)
            and time in (None, f"{_local(r.at, now):%H:%M}")
        ]
        if not found:
            raise ReminderNotFoundError("nenhum lembrete com esse assunto")
        if len(found) > 1:
            options = "; ".join(f"{_local(r.at, now):%d/%m %H:%M} {r.text}" for r in found)
            raise ToolArgumentError(f"mais de um lembrete: {options}. Passe 'time'.")
        return found[0]
