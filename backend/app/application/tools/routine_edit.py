from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import (
    date_arg,
    int_arg,
    matches,
    object_schema,
    opt_int,
    opt_str,
    same,
    str_arg,
)
from app.domain.exceptions import DomainError, NothingToConfirmError, ToolArgumentError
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
SHIFT_MIN, SHIFT_MAX = 5, 480
SHIFTS_KEPT = 8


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


def _shift_arg(args: Mapping[str, object]) -> int:
    minutes = int_arg(args, "minutes")
    if not SHIFT_MIN <= minutes <= SHIFT_MAX:
        raise ToolArgumentError(f"minutes deve ficar entre {SHIFT_MIN} e {SHIFT_MAX}")
    return minutes


def _minute_of_day(start: str) -> int | None:
    m = TIME.fullmatch(start.strip())
    if not m or int(m[1]) > LAST_HOUR or int(m[2]) > LAST_MINUTE:
        return None
    return int(m[1]) * 60 + int(m[2])


def _staying(titles: list[str]) -> str:
    return f" Não mudei {', '.join(titles)}: passaria da meia-noite." if titles else ""


def _tasks_words(count: int) -> str:
    return f"{count} tarefa{'' if count == 1 else 's'}"


@dataclass(slots=True)
class _Move:
    title: str
    target: str  # absolute, so writing it again never pushes further
    done: bool = False


class ShiftToday(Tool):
    spec = ToolSpec(
        name="shift_today",
        description="Atrasa as tasks de hoje ainda não começadas ('atrasei uma hora').",
        parameters=object_schema({"minutes": ("integer", "Minutos, de 5 a 480.")}, ["minutes"]),
        segment="agenda",
        requires_confirmation=True,
    )

    def __init__(
        self, source: RoutineSourcePort, writer: RoutineWriterPort, clock: Callable[[], datetime]
    ) -> None:
        self._source = source
        self._writer = writer
        self._clock = clock
        self._runs: dict[str, dict[str, _Move]] = {}  # by call key
        self._lock = asyncio.Lock()  # a run that timed out is still writing

    async def confirm_text(self, args: Mapping[str, object]) -> str:
        minutes = _shift_arg(args)
        moving, staying = await self._plan(minutes)
        if not moving:
            titles = [title for _, title in staying]
            raise NothingToConfirmError("Não há tarefas de hoje para empurrar." + _staying(titles))
        return f"Empurrar {_tasks_words(len(moving))} de hoje em {minutes} minutos"

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        minutes = _shift_arg(args)
        async with self._lock:
            moves = self._runs.setdefault(key, {})
            while len(self._runs) > SHIFTS_KEPT:
                del self._runs[next(iter(self._runs))]
            moving, staying = await self._plan(minutes)
            staying = [title for i, title in staying if i not in moves]
            todo = [(i, m) for i, m in moving if i not in moves or not moves[i].done]
            failed = await self._write(moves, todo)
            done = sum(m.done for m in moves.values())
        if failed:
            total = done + sum(i not in moves or not moves[i].done for i, _ in todo)
            head = f"Empurrei {done} de {_tasks_words(total)}. Parei porque falhou em {failed}."
            if done:  # a new shift counts from the new times
                head += " Mova as que faltam pelo nome, porque outro atraso empurra de novo"
                head += " as já movidas."
            return head + _staying(staying)
        if not done:
            return "Não há tarefas de hoje para empurrar." + _staying(staying)
        return f"Empurrei {_tasks_words(done)} em {minutes} minutos." + _staying(staying)

    async def _write(self, moves: dict[str, _Move], todo: list[tuple[str, _Move]]) -> str | None:
        """One by one; the title of the one that failed, where it stops."""
        for task_id, planned in todo:
            move = moves.setdefault(task_id, planned)  # remembered before the write
            try:
                await self._writer.update(task_id, start=move.target)
            except DomainError:
                return move.title
            move.done = True
        return None

    async def _plan(self, minutes: int) -> tuple[list[tuple[str, _Move]], list[tuple[str, str]]]:
        """Today's planned tasks still ahead, latest first, and those (id, title) that cannot."""
        now = self._clock()
        today = now.date()
        ahead = sorted(
            (
                (at, task)
                for task in await self._source.tasks(today, today + timedelta(days=1))
                if task.id
                and task.status == "Planejada"
                and (at := _minute_of_day(task.start)) is not None
                and at > now.hour * 60 + now.minute
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        moving: list[tuple[str, _Move]] = []
        staying: list[tuple[str, str]] = []
        for at, task in ahead:
            hour, minute = divmod(at + minutes, 60)
            if hour > LAST_HOUR:
                staying.append((task.id, task.title))
            else:
                moving.append((task.id, _Move(task.title, f"{hour:02d}:{minute:02d}")))
        return moving, staying
