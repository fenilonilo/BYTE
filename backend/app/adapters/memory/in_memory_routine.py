from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app.domain.exceptions import RoutineSourceError
from app.domain.routine import RoutineTask
from app.ports.routine_source import RoutineSourcePort
from app.ports.routine_writer import RoutineWriterPort

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import date


class InMemoryRoutine(RoutineSourcePort, RoutineWriterPort):
    def __init__(self, tasks: Iterable[RoutineTask] = ()) -> None:
        self.items: dict[str, RoutineTask] = {t.id: t for t in tasks}

    async def notes(self) -> str:
        return ""

    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        return tuple(t for t in self.items.values() if start <= t.day < end)

    def _get(self, task_id: str) -> RoutineTask:
        try:
            return self.items[task_id]
        except KeyError as exc:
            raise RoutineSourceError("task not found") from exc

    async def set_status(self, task_id: str, status: str) -> None:
        self.items[task_id] = replace(self._get(task_id), status=status)

    async def update(
        self,
        task_id: str,
        *,
        day: date | None = None,
        start: str | None = None,
        minutes: int | None = None,
        title: str | None = None,
        minimum: str | None = None,
        notes: str | None = None,
    ) -> None:
        changes = {
            "day": day,
            "start": start,
            "minutes": minutes,
            "title": title,
            "minimum": minimum,
            "notes": notes,
        }
        self.items[task_id] = replace(
            self._get(task_id), **{k: v for k, v in changes.items() if v is not None}
        )

    async def create(
        self,
        day: date,
        *,
        start: str,
        minutes: int | None,
        title: str,
        kind: str,
        minimum: str,
        notes: str,
    ) -> RoutineTask:
        task = RoutineTask(
            day, start, minutes, title, kind, "Planejada", minimum, notes, f"t{len(self.items) + 1}"
        )
        self.items[task.id] = task
        return task

    async def aclose(self) -> None:
        return None
