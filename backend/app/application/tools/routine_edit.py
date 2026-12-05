from __future__ import annotations

import re
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import (
    date_arg,
    matches,
    object_schema,
    opt_int,
    opt_str,
    same,
    str_arg,
)
from app.domain.exceptions import ToolArgumentError
from app.domain.routine import STATUSES, RoutineTask, task_line
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import date, datetime

    from app.ports.routine_source import RoutineSourcePort
    from app.ports.routine_writer import RoutineWriterPort

MAX_LINE = 160
TIME = re.compile(r"(\d{1,2}):(\d{2})")
LAST_HOUR, LAST_MINUTE = 23, 59


def _day_arg(args: Mapping[str, object], name: str, today: date) -> date:
    return today if args.get(name) is None else date_arg(args, name)


def _start_arg(args: Mapping[str, object]) -> str | None:
    raw = opt_str(args, "start")
    if raw is None:
        return None
    m = TIME.fullmatch(raw)
    if not m or int(m[1]) > LAST_HOUR or int(m[2]) > LAST_MINUTE:
        raise ToolArgumentError("start deve ser HH:MM")
    return f"{int(m[1]):02d}:{m[2]}"


def _when(day: date, today: date) -> str:
    return {0: "hoje", 1: "amanhã"}.get((day - today).days, f"{day:%d/%m}")


def _status(raw: str) -> str:
    for status in STATUSES:
        if same(raw, status):
            return status
    raise ToolArgumentError(f"status deve ser um de: {', '.join(STATUSES)}")


async def _find(source: RoutineSourcePort, query: str, day: date) -> RoutineTask:
    """The day's one task whose title or kind fits; an ambiguous query lists the options."""
    found = [
        t
        for t in await source.tasks(day, day + timedelta(days=1))
        if t.id and (matches(query, t.title) or matches(query, t.kind))
    ]
    if len(found) > 1:  # "Go" is a kind and part of a title: an exact title wins
        found = [t for t in found if same(query, t.title)] or found
    if not found:
        raise ToolArgumentError(f"nenhuma task '{query}' em {day:%d/%m}")
    if len(found) > 1:
        options = "; ".join(f"{t.start} {t.title}".strip() for t in found)
        raise ToolArgumentError(f"mais de uma task: {options}. Diga qual.")
    return found[0]


class CheckinTask(Tool):
    spec = ToolSpec(
        name="checkin_task",
        description=(
            "Marca uma task da rotina no Notion: 'fiz o Go' = Feita, 'fiz só o mínimo da "
            "corrida' = Mínima, 'furei o inglês' = Furou."
        ),
        parameters=object_schema(
            {
                "task": ("string", "Título ou tipo da task, ex.: Go, corrida."),
                "status": ("string", "Feita, Mínima, Furou ou Planejada."),
                "date": ("string", "Dia AAAA-MM-DD. Omitido: hoje."),
            },
            required=["task", "status"],
        ),
        segment="agenda",
    )

    def __init__(
        self, source: RoutineSourcePort, writer: RoutineWriterPort, clock: Callable[[], datetime]
    ) -> None:
        self._source = source
        self._writer = writer
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        today = self._clock().date()
        status = _status(str_arg(args, "status"))
        task = await _find(self._source, str_arg(args, "task"), _day_arg(args, "date", today))
        await self._writer.set_status(task.id, status)
        return f"{task.title} de {_when(task.day, today)}: {status}."


class EditTask(Tool):
    spec = ToolSpec(
        name="edit_task",
        description=(
            "Muda uma task da rotina no Notion: remarcar dia ou hora, duração, título, versão "
            "mínima ou notas. Só os campos dados mudam."
        ),
        parameters=object_schema(
            {
                "task": ("string", "Título ou tipo da task, ex.: Go, corrida."),
                "date": ("string", "Dia atual da task, AAAA-MM-DD. Omitido: hoje."),
                "new_date": ("string", "Novo dia, AAAA-MM-DD."),
                "start": ("string", "Novo horário HH:MM."),
                "minutes": ("integer", "Nova duração em minutos."),
                "title": ("string", "Novo título."),
                "minimum": ("string", "Nova versão mínima."),
                "notes": ("string", "Novas notas."),
            },
            required=["task"],
        ),
        segment="agenda",
    )

    def __init__(
        self, source: RoutineSourcePort, writer: RoutineWriterPort, clock: Callable[[], datetime]
    ) -> None:
        self._source = source
        self._writer = writer
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        today = self._clock().date()
        task = await _find(self._source, str_arg(args, "task"), _day_arg(args, "date", today))
        new_day = None if args.get("new_date") is None else date_arg(args, "new_date")
        start, minutes = _start_arg(args), opt_int(args, "minutes")
        title, minimum, notes = (opt_str(args, n) for n in ("title", "minimum", "notes"))
        given = [
            f"{label} {value}"
            for label, value in (
                ("dia", None if new_day is None else _when(new_day, today)),
                ("início", start),
                ("duração", minutes),
                ("título", title),
                ("mínimo", minimum),
                ("notas", notes),
            )
            if value is not None
        ]
        if not given:
            raise ToolArgumentError("diga o que mudar")
        await self._writer.update(
            task.id,
            day=new_day,
            start=start,
            minutes=minutes,
            title=title,
            minimum=minimum,
            notes=notes,
        )
        return f"{task.title} atualizada: {', '.join(given)}."[:MAX_LINE]


class CreateTask(Tool):
    spec = ToolSpec(
        name="create_task",
        description="Cria uma task da rotina no Notion, status Planejada.",
        parameters=object_schema(
            {
                "date": ("string", "Dia AAAA-MM-DD."),
                "title": ("string", "Título."),
                "kind": ("string", "Tipo: Go, Inglês, Saúde, Entrevista."),
                "start": ("string", "Horário HH:MM."),
                "minutes": ("integer", "Duração em minutos."),
                "minimum": ("string", "Versão mínima."),
                "notes": ("string", "Notas."),
            },
            required=["date", "title", "kind"],
        ),
        segment="agenda",
    )

    def __init__(self, writer: RoutineWriterPort) -> None:
        self._writer = writer

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        task = await self._writer.create(
            date_arg(args, "date"),
            start=_start_arg(args) or "",
            minutes=opt_int(args, "minutes"),
            title=str_arg(args, "title"),
            kind=str_arg(args, "kind"),
            minimum=opt_str(args, "minimum") or "",
            notes=opt_str(args, "notes") or "",
        )
        return f"Task criada: {task_line(task)[2:][:MAX_LINE]}"
