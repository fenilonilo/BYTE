from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import TYPE_CHECKING, Any

from app.domain.exceptions import HostStatusUnavailableError
from app.domain.host_status import Container, Disk, HostStatus
from app.ports.host_status import HostStatusPort

if TYPE_CHECKING:
    from pathlib import Path


def _time(raw: object) -> datetime | None:
    return datetime.fromisoformat(raw) if isinstance(raw, str) else None


def parse(raw: dict[str, Any]) -> HostStatus:
    when = _time(raw["time"])
    if when is None or when.tzinfo is None:
        raise ValueError("time needs an offset")
    mem: dict[str, Any] = raw.get("mem") or {}
    backup: dict[str, Any] = raw.get("backup") or {}
    tailscale: dict[str, Any] = raw.get("tailscale") or {}
    return HostStatus(
        time=when,
        mem_total=mem.get("total"),
        mem_available=mem.get("available"),
        disks=tuple(Disk(str(d["mount"]), int(d["pct"])) for d in raw.get("disks") or ()),
        containers=tuple(
            Container(str(c["name"]), str(c["state"]), c.get("health") or None)
            for c in raw.get("containers") or ()
        ),
        backup_time=_time(backup.get("last_dir_time")),
        backup_result=backup.get("last_result"),
        tailscale_online=tailscale.get("online"),
    )


class JsonHostStatus(HostStatusPort):
    """Reads `status.json` from `deploy/host-status/host-status.sh` (mounted read-only)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    async def read(self) -> HostStatus:
        try:
            raw = json.loads(await asyncio.to_thread(self._path.read_text, encoding="utf-8"))
            return parse(raw)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HostStatusUnavailableError("host status unreadable") from exc
