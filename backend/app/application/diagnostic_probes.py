from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.server_status import server_report
from app.domain.documents import stalled
from app.domain.exceptions import DocumentError, MuseError, MusicOfflineError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime
    from pathlib import Path

    from app.application.diagnostics import ProbeResult
    from app.application.holiday_calendar import HolidayCalendar
    from app.domain.parcels import MailboxState, QuotaState
    from app.ports.calendar import CalendarPort
    from app.ports.climate import ClimatePort
    from app.ports.document_store import DocumentStorePort
    from app.ports.expenses import ExpensesPort
    from app.ports.health import HealthPort
    from app.ports.host_status import HostStatusPort
    from app.ports.knowledge import KnowledgeStorePort
    from app.ports.light import LightPort
    from app.ports.lists import TaskListsPort
    from app.ports.live_video import LiveVideoPort
    from app.ports.muse_queue import MuseQueuePort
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


def holidays(
    calendar: HolidayCalendar, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        # through the cache: a source that is down must not alert while the year is known
        if await calendar.ready(clock().year):
            return OK
        return "degraded", "sem os feriados nacionais deste ano"

    return probe


def parcel_tracker(
    read: Callable[[datetime], Awaitable[QuotaState]], clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        state = await read(clock())  # reads the counters, never spends a request
        if state.refused:
            return "error", "credencial recusada (401)"
        used = f"{state.used} consultas em 30 dias"
        if state.resting_until:
            return "degraded", f"descansando até {state.resting_until:%d/%m %H:%M}; {used}"
        if state.spent:
            return "degraded", f"limite atingido; {used}"
        return "ok", used

    return probe


def parcel_mail(
    read: Callable[[datetime], Awaitable[MailboxState]], clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        state = await read(clock())  # reads the state, never calls Google
        if state.refused == "token":
            return "error", "o Google recusou o login do Gmail; rode scripts/gmail_login.py"
        if state.refused:
            return "error", "o Gmail negou o acesso; confira se a API do Gmail está ligada"
        last = f"{state.read_at:%d/%m %H:%M}" if state.read_at else ""
        if state.failing:
            return "degraded", f"não consegui ler o Gmail; última leitura {last or 'nenhuma'}"
        if not last:
            return "ok", "ainda não li"
        # never degraded for these: advertising always counts, and it would alert for ever
        return "ok", f"última leitura {last}; {state.unknown} e-mails de loja não reconhecidos"

    return probe


def parcel_phone(
    read: Callable[[datetime], Awaitable[tuple[datetime | None, int]]],
    clock: Callable[[], datetime],
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        last, unknown = await read(clock())
        if last is None:
            return "off", "nenhum aviso recebido ainda"
        return "ok", f"último aviso {last:%d/%m %H:%M}; {unknown} não reconhecidos"

    return probe


def parcel_links(
    unreadable: Callable[[], Awaitable[int]],
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        count = await unreadable()  # reads the state, never opens a page
        if count:
            return "degraded", f"{count} link(s) que não consigo ler"
        return "ok", "todos os links são lidos"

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


def _plans_state(files: Sequence[Path]) -> ProbeResult:
    # the plan files themselves: their folders may be traversable without being listable
    readable = [f for f in files if f.is_file() and os.access(f, os.R_OK)]
    if not readable:
        return "error", "planos inexistentes ou ilegíveis"
    if len(readable) < len(files):
        return "degraded", f"{len(readable)} de {len(files)} planos legíveis"
    if not all(os.access(f, os.W_OK) and os.access(f.parent, os.W_OK) for f in files):
        return "degraded", "só leitura"
    return OK


def plans_dir(files: Sequence[Path]) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        return await asyncio.to_thread(_plans_state, files)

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


def muse(queue: MuseQueuePort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        try:
            await queue.recent(1)
        except MuseError:
            return "error", "fila do Muse indisponível"
        return OK

    return probe


def documents(
    store: DocumentStorePort, inbox: Path, clock: Callable[[], datetime]
) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        try:
            docs = await store.all()
        except DocumentError:
            return "error", "pasta de documentos indisponível"
        if stalled(docs, clock()):
            return "error", "ajudante parado: pedido na fila há mais de 5 min"
        if not os.access(inbox, os.W_OK):
            return "error", "pasta de pedidos sem permissão de escrita"
        return OK

    return probe


def live_video(port: LiveVideoPort) -> Callable[[], Awaitable[ProbeResult]]:
    async def probe() -> ProbeResult:
        await port.ping()
        return "ok", "go2rtc no ar"

    return probe
