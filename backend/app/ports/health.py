from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.health import ExamHistory, ExamResult


class HealthPort(ABC):
    """The owner's lab results: latest per analyte, and the history of one."""

    @abstractmethod
    async def summary(self) -> tuple[ExamResult, ...]:
        """Latest result of every analyte. Raises HealthUnavailableError."""

    @abstractmethod
    async def exam(self, name: str) -> ExamHistory:
        """Latest and previous value of one analyte, found by name or synonym.

        Raises UnknownExamError (no match or ambiguous) and HealthUnavailableError."""
