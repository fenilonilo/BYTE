from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.health import find_exam
from app.ports.health import HealthPort

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.health import ExamHistory, ExamResult


class InMemoryHealth(HealthPort):
    def __init__(self, histories: Sequence[ExamHistory] = ()) -> None:
        self._histories = tuple(histories)

    async def summary(self) -> tuple[ExamResult, ...]:
        return tuple(h.latest for h in self._histories)

    async def exam(self, name: str) -> ExamHistory:
        return find_exam(name, self._histories)
