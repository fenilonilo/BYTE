from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.server_status import server_report
from app.domain.exceptions import MusicOfflineError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime
    from pathlib import Path

    from app.application.diagnostics import ProbeResult
    from app.ports.calendar import CalendarPort
    from app.ports.climate import ClimatePort
    from app.ports.expenses import ExpensesPort
    from app.ports.health import HealthPort
    from app.ports.host_status import HostStatusPort
    from app.ports.knowledge import KnowledgeStorePort
    from app.ports.light import LightPort
    from app.ports.lists import TaskListsPort
    from app.ports.music import MusicPort
    from app.ports.routine_source import RoutineSourcePort
    from app.ports.speech import SpeechPort
    from app.ports.weather import WeatherPort

OK: ProbeResult = ("ok", "")
MAX_REASON = 120


def fixed(status_reason: ProbeResult) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        return status_reason

    return probe


async def _devices(
    names: Sequence[str], read: Callable[[str], Awaitable[object]], noun: str
) -> ProbeResult:
    if not names:
        return "error", f"nenhum {noun} encontrado"
    results = await asyncio.gather(*(read(n) for n in names), return_exceptions=True)
    failed = sum(isinstance(r, Exception) for r in results)
    if failed == 0:
        return "ok", f"{len(names)} {noun}(s)"
    return ("error" if failed == len(names) else "degraded"), (
        f"{failed} de {len(names)} {noun}(s) sem resposta"
    )


def lights(port: LightPort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        return await _devices(await port.devices(), port.get_state, "lâmpada")

    return probe


def climate(port: ClimatePort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        return await _devices(await port.devices(), port.get_state, "ar-condicionado")

    return probe


def music(port: MusicPort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        try:
            await port.state()
        except MusicOfflineError:
            return "degraded", "nenhum dispositivo Spotify ativo"
        return OK

    return probe


def calendar(
    port: CalendarPort, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        await port.list_events(clock().date())
        return OK

    return probe


def task_lists(port: TaskListsPort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        await port.lists()
        return OK

    return probe


def notion(
    port: RoutineSourcePort, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        today = clock().date()
        await port.tasks(today, today + timedelta(days=6 - today.weekday()))
        return OK

    return probe


def finance(
    port: ExpensesPort, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        today = clock().date()
        await port.month_total(today.year, today.month)
        return OK

    return probe


def health(port: HealthPort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        await port.summary()
        return OK

    return probe


def weather(port: WeatherPort, home: str) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        await port.forecast(await port.find_place(home))
        return OK

    return probe


def speech(port: SpeechPort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        if not await port.synthesize("ok"):
            return "error", "o modelo de voz não carregou"
        return OK

    return probe


def knowledge(port: KnowledgeStorePort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        await port.documents()
        return OK

    return probe


def _folder_state(folder: Path) -> ProbeResult:
    if not folder.is_dir() or not os.access(folder, os.R_OK):
        return "error", "pasta inexistente ou ilegível"
    if not os.access(folder, os.W_OK):
        return "degraded", "só leitura"
    return OK


def plans_dir(folder: Path) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        return await asyncio.to_thread(_folder_state, folder)

    return probe


def host(
    port: HostStatusPort, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        report = await server_report(port, clock())
        if report.ok:
            return OK
        # degraded, not error: the server has its own phone alert
        return "degraded", "; ".join(report.problems)[:MAX_REASON]

    return probe
