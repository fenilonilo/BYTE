from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class MuseTaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    EXPIRED = "expired"


FINISHED = frozenset({MuseTaskStatus.DONE, MuseTaskStatus.FAILED, MuseTaskStatus.EXPIRED})
MAX_INSTRUCTION = 4_000
EXPIRY = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class MuseTask:
    id: str
    instruction: str
    status: MuseTaskStatus
    created_at: datetime
    result: str | None = None
    error: str | None = None
