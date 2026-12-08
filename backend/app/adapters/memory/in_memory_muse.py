from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING
from uuid import uuid4

from app.domain.muse import EXPIRY, FINISHED, MuseTask, MuseTaskStatus
from app.ports.muse_queue import MuseQueuePort

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

HISTORY = 20


class InMemoryMuseQueue(MuseQueuePort):
    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._live: dict[str, MuseTask] = {}
        self._history: dict[str, MuseTask] = {}

    async def submit(self, instruction: str) -> MuseTask:
        task = MuseTask(
            uuid4().hex[:12],
            instruction,
            MuseTaskStatus.PENDING,
            self._clock().replace(microsecond=0),
        )
        self._live[task.id] = task
        return task

    async def get(self, task_id: str) -> MuseTask | None:
        return self._live.get(task_id) or self._history.get(task_id)

    async def recent(self, limit: int) -> tuple[MuseTask, ...]:
        tasks = [*self._live.values(), *self._history.values()]
        return tuple(sorted(tasks, key=lambda t: (t.created_at, t.id), reverse=True)[:limit])

    async def unannounced_finished(self) -> tuple[MuseTask, ...]:
        now = self._clock()
        for task in list(self._live.values()):
            if task.status is MuseTaskStatus.PENDING and now - task.created_at >= EXPIRY:
                self._live[task.id] = replace(task, status=MuseTaskStatus.EXPIRED)
        return tuple(t for t in self._live.values() if t.status in FINISHED)

    async def archive(self, task_id: str) -> None:
        task = self._live.get(task_id)
        if task is None or task.status not in FINISHED:
            return
        del self._live[task_id]
        self._history[task_id] = task
        while len(self._history) > HISTORY:
            del self._history[next(iter(self._history))]

    def finish(
        self,
        task_id: str,
        status: MuseTaskStatus,
        result: str | None = None,
        error: str | None = None,
    ) -> None:
        """Test hook standing in for the bridge."""
        self._live[task_id] = replace(
            self._live[task_id], status=status, result=result, error=error
        )
