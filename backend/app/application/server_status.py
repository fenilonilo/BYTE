from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.domain.exceptions import HostStatusUnavailableError
from app.domain.host_status import problems

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import datetime

    from app.domain.host_status import HostStatus
    from app.ports.host_status import HostStatusPort
    from app.ports.logger import LoggerPort
    from app.ports.push import PushPort

POLL_SECONDS = 300.0
UNAVAILABLE = "o status do servidor está indisponível"


@dataclass(frozen=True, slots=True)
class ServerReport:
    ok: bool
    summary: str
    problems: tuple[str, ...]


def _ok_line(status: HostStatus) -> str:
    parts = [f"{sum(c.state == 'running' for c in status.containers)} containers rodando"]
    if status.disks:
        parts.append(f"disco {status.disks[0].pct}%")
    if (mem := status.mem_used_pct) is not None:
        parts.append(f"memória {mem}%")
    if (b := status.backup_time) is not None:
        day = "de hoje" if b.date() == status.time.date() else f"de {b:%d/%m}"
        parts.append(f"backup {day} {b:%H:%M}")
    return "Servidor ok: " + ", ".join(parts) + "."


async def server_report(port: HostStatusPort, now: datetime) -> ServerReport:
    try:
        status = await port.read()
    except HostStatusUnavailableError:
        return ServerReport(False, f"Servidor com problemas: {UNAVAILABLE}.", (UNAVAILABLE,))
    if found := problems(status, now):
        return ServerReport(False, "Servidor com problemas: " + "; ".join(found) + ".", found)
    return ServerReport(True, _ok_line(status), ())


async def run_server_alerts(
    port: HostStatusPort,
    push: PushPort,
    clock: Callable[[], datetime],
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop: each new problem reaches the phone once; a cleared one may alert again."""
    told: set[str] = set()
    while True:
        try:
            found = (await server_report(port, clock())).problems
            fresh = [p for p in found if p not in told]
            told &= set(found)
            if fresh and await push.send("Servidor", "; ".join(fresh), "urgent", "system"):
                told |= set(fresh)  # an undelivered alert is retried on the next poll
        except Exception as exc:  # never let the loop die
            log.error("server_alerts.failed", error=type(exc).__name__)
        await sleep(POLL_SECONDS)
