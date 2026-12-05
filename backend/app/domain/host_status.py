from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

STALE_AFTER = timedelta(minutes=10)
BACKUP_MAX_AGE = timedelta(hours=26)
DISK_LIMIT_PCT = 90
MEM_MIN_PCT = 5
BAD_STATES = frozenset({"exited", "restarting", "dead"})


@dataclass(frozen=True, slots=True)
class Container:
    name: str
    state: str
    health: str | None = None


@dataclass(frozen=True, slots=True)
class Disk:
    mount: str
    pct: int


@dataclass(frozen=True, slots=True)
class HostStatus:
    """Snapshot written by the host timer; a `None` field means the host could not tell."""

    time: datetime
    mem_total: int | None = None
    mem_available: int | None = None
    disks: tuple[Disk, ...] = ()
    containers: tuple[Container, ...] = ()
    backup_time: datetime | None = None
    backup_result: str | None = None
    tailscale_online: bool | None = None

    @property
    def mem_used_pct(self) -> int | None:
        if not self.mem_total or self.mem_available is None:
            return None
        return round(100 - 100 * self.mem_available / self.mem_total)


def problems(status: HostStatus, now: datetime) -> tuple[str, ...]:
    """Stable, number-free texts: the alert loop dedupes on them."""
    out: list[str] = []
    if now - status.time > STALE_AFTER:
        out.append("o status do servidor está desatualizado")
    for c in status.containers:
        if c.state in BAD_STATES:
            out.append(f"container {c.name} {c.state}")
        elif c.health == "unhealthy":
            out.append(f"container {c.name} unhealthy")
    out += [
        f"disco {d.mount} acima de {DISK_LIMIT_PCT}%"
        for d in status.disks
        if d.pct >= DISK_LIMIT_PCT
    ]
    if (
        status.mem_total
        and status.mem_available is not None
        and status.mem_available * 100 < status.mem_total * MEM_MIN_PCT
    ):
        out.append(f"memória disponível abaixo de {MEM_MIN_PCT}%")
    if status.backup_time is not None and now - status.backup_time > BACKUP_MAX_AGE:
        out.append("backup com mais de 26 horas")
    if status.backup_result not in (None, "success"):
        out.append("o último backup falhou")
    if status.tailscale_online is False:
        out.append("tailscale offline")
    return tuple(out)
