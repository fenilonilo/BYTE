from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import (
    date_arg,
    datetime_arg,
    int_arg,
    matches,
    object_schema,
    opt_int,
    opt_str,
    str_arg,
)
from app.application.tools.projects import render_hits
from app.domain.exceptions import EventNotFoundError, ToolArgumentError
from app.domain.routine import task_line
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.domain.world import CalendarEvent
    from app.ports.calendar import CalendarPort
    from app.ports.embedder import EmbedderPort
    from app.ports.knowledge import KnowledgeStorePort
    from app.ports.routine_source import RoutineSourcePort

# The routine file is indexed with the project documents under this reserved project name, so
# the model gets the few chunks that answer it instead of the whole file.
ROUTINE = "rotina"
NOTION_DOC = "rotina-notion.md"  # the Notion copy, beside the routine file
ROUTINE_TOP_K = 3
MAX_TASK_DAYS = 14
MAX_TASK_LINE = 200  # notes run long; time, title, status and minimum come first

# The model names an event the way the owner does: title, day and maybe the time. Ids stay in
# code, so the model never reads them aloud nor asks the owner for one.
FIND = {
    "title": ("string", "Nome do evento como o usuário disse, ex.: dentista."),
    "date": ("string", "Dia do evento, AAAA-MM-DD."),
    "time": ("string", "Hora de início HH:MM, só para desempatar dois eventos de mesmo nome."),
}


def _label(event: CalendarEvent) -> str:
    return f"{event.start:%d/%m %H:%M} {event.title}"


async def find_event(calendar: CalendarPort, args: Mapping[str, object]) -> CalendarEvent:
    event_id = opt_str(args, "event_id")  # the panel deletes the event it shows by id
    if event_id is not None:
        return await calendar.get_event(event_id)
    title, time = str_arg(args, "title"), opt_str(args, "time")
    found = [
        e
        for e in await calendar.list_events(date_arg(args, "date"))
        if matches(title, e.title) and time in (None, f"{e.start:%H:%M}")
    ]
    if not found:
        raise EventNotFoundError("nenhum evento com esse nome nesse dia")
    if len(found) > 1:
        options = "; ".join(_label(e) for e in found)
        raise ToolArgumentError(f"mais de um evento: {options}. Passe 'time'.")
    return found[0]


class ListEvents(Tool):
    spec = ToolSpec(
        name="list_events",
        description="Lista os eventos de um dia.",
        parameters=object_schema({"date": ("string", "Dia no formato AAAA-MM-DD.")}),
        segment="agenda",
    )

    def __init__(self, calendar: CalendarPort) -> None:
        self._calendar = calendar

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        events = await self._calendar.list_events(date_arg(args, "date"))
        lines = [f"{e.start:%H:%M} {e.title} ({e.duration_minutes} min)" for e in events]
        return "; ".join(lines) or "nenhum evento"


class CreateEvent(Tool):
    spec = ToolSpec(
        name="create_event",
        description="Cria um evento no calendário.",
        parameters=object_schema(
            {
                "title": ("string", "Título do evento."),
                "start": ("string", "Início em ISO 8601, ex.: 2026-10-06T15:00:00-03:00."),
                "duration_minutes": ("integer", "Duração em minutos."),
            }
        ),
        segment="agenda",
    )

    def __init__(self, calendar: CalendarPort) -> None:
        self._calendar = calendar

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        duration = int_arg(args, "duration_minutes")
        if duration <= 0:
            raise ToolArgumentError("duration_minutes deve ser positivo")
        event = await self._calendar.create_event(
            key, str_arg(args, "title"), datetime_arg(args, "start"), duration
        )
        return f"Evento criado: {_label(event)}"


class UpdateEvent(Tool):
    spec = ToolSpec(
        name="update_event",
        description="Muda horário, duração ou nome de um evento. Passe só o que muda.",
        parameters=object_schema(
            {
                **FIND,
                "new_start": ("string", "Novo início em ISO 8601."),
                "new_duration_minutes": ("integer", "Nova duração em minutos."),
                "new_title": ("string", "Novo nome."),
            },
            required=["title", "date"],
        ),
        segment="agenda",
    )

    def __init__(self, calendar: CalendarPort) -> None:
        self._calendar = calendar

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        event = await find_event(self._calendar, args)
        start = event.start if args.get("new_start") is None else datetime_arg(args, "new_start")
        duration = opt_int(args, "new_duration_minutes") or event.duration_minutes
        if duration <= 0:
            raise ToolArgumentError("new_duration_minutes deve ser positivo")
        title = opt_str(args, "new_title") or event.title
        updated = await self._calendar.update_event(event.id, title, start, duration)
        return f"Evento atualizado: {_label(updated)} ({updated.duration_minutes} min)"


class DeleteEvent(Tool):
    spec = ToolSpec(
        name="delete_event",
        description="Apaga um evento do calendário. Exige confirmação do usuário.",
        parameters=object_schema(FIND, required=["title", "date"]),
        segment="agenda",
        requires_confirmation=True,
    )

    def __init__(self, calendar: CalendarPort) -> None:
        self._calendar = calendar

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        event = await find_event(self._calendar, args)
        await self._calendar.delete_event(event.id)
        return f"Evento apagado: {_label(event)}"

    def summarize(self, args: Mapping[str, object]) -> str:
        title = str_arg(args, "title")
        if opt_str(args, "event_id") is not None:  # the panel route filled the real title
            return f'Apagar o evento "{title}"'
        day = date_arg(args, "date")
        time = opt_str(args, "time")
        return f'Apagar o evento "{title}" de {day:%d/%m}' + (f" às {time}" if time else "")


class SearchRoutine(Tool):
    spec = ToolSpec(
        name="search_routine",
        description=(
            "Busca na rotina do usuário (horários fixos, estudos, treinos, o que está pausado). "
            "Use antes de planejar ou encaixar algo. Uma busca basta."
        ),
        parameters=object_schema({"query": ("string", "O que procurar, ex.: corrida hoje.")}),
        segment="agenda",
    )

    def __init__(self, store: KnowledgeStorePort, embedder: EmbedderPort) -> None:
        self._store = store
        self._embedder = embedder

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        (vector,) = await self._embedder.embed([str_arg(args, "query")])
        hits = await self._store.search(vector, self._embedder.model, ROUTINE_TOP_K, ROUTINE)
        return render_hits(hits) or "rotina não cadastrada"


class RoutineTasks(Tool):
    spec = ToolSpec(
        name="routine_tasks",
        description=(
            "Lista as tasks planejadas no Notion (Go, corrida, estudos) de um dia ou período, "
            "com horário, status (Planejada, Feita, Mínima, Furou) e versão mínima. Use para "
            "'o que tenho hoje/amanhã/na quarta', 'o que furou essa semana', 'já corri hoje?'."
        ),
        parameters=object_schema(
            {
                "date": ("string", "Primeiro dia, AAAA-MM-DD. Omitido: hoje."),
                "days": ("integer", "Quantos dias a partir de date, 1 a 14. Omitido: 1."),
                "status": ("string", "Só tasks com este status, ex.: Furou."),
                "kind": ("string", "Só tasks deste tipo, ex.: Go ou Saúde."),
            },
            required=[],
        ),
        segment="agenda",
    )

    def __init__(self, source: RoutineSourcePort, clock: Callable[[], datetime]) -> None:
        self._source = source
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        start = self._clock().date() if args.get("date") is None else date_arg(args, "date")
        days = opt_int(args, "days") or 1
        if not 1 <= days <= MAX_TASK_DAYS:
            raise ToolArgumentError(f"days deve ser de 1 a {MAX_TASK_DAYS}")
        status, kind = opt_str(args, "status"), opt_str(args, "kind")
        tasks = [
            t
            for t in await self._source.tasks(start, start + timedelta(days=days))
            if (status is None or matches(status, t.status))
            and (kind is None or matches(kind, t.kind))
        ]
        tasks.sort(key=lambda t: (t.day, t.start))  # Notion sorts by day only
        lines = (task_line(t)[2:][:MAX_TASK_LINE] for t in tasks)
        return "\n".join(lines) or "nenhuma task no Notion nesse período"
