from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

MAX_TITLE = 80
MAX_REQUEST = 4000
MAX_ATTACHMENT = 20_000
MAX_ACTIVE = 5
STALL_AFTER = timedelta(minutes=5)

_ID = re.compile(r"[0-9a-f]{12}")


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    WORKING = "working"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class DocumentJob:
    id: str
    title: str
    request: str
    attachment: str
    created: datetime


@dataclass(frozen=True, slots=True)
class Document:
    id: str
    title: str
    status: DocumentStatus
    created: datetime
    reason: str = ""
    announced: bool = False
    has_pdf: bool = False


def document_id(key: str, now: datetime) -> str:
    return hashlib.sha256(f"{key}|{now.isoformat()}".encode()).hexdigest()[:12]


def is_valid_id(raw: str) -> bool:
    return _ID.fullmatch(raw) is not None


def stalled(docs: Sequence[Document], now: datetime) -> bool:
    """True when something has waited past STALL_AFTER while no job is working."""
    if any(d.status is DocumentStatus.WORKING for d in docs):
        return False
    return any(d.status is DocumentStatus.QUEUED and now - d.created > STALL_AFTER for d in docs)
