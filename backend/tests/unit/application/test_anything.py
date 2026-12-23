from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_host_status import InMemoryHostStatus
from app.adapters.memory.in_memory_state import InMemoryState
from app.adapters.memory.in_memory_weather import FIRST_DAY, GOIANIA, START, InMemoryWeather
from app.application.anything import (
    AnythingToKnow,
    HeldAndMissed,
    broken_now,
    holiday_ahead,
    rain_today,
    server_now,
    unless_muted,
)
from app.application.diagnostics import CheckSpec, Diagnostics, ProbeResult
from app.application.holiday_calendar import HolidayCalendar
from app.application.notice_desk import NoticeDesk
from app.domain.holidays import Holiday
from app.domain.phrases import PHRASES, Phrases
from app.domain.reminders import Reminder, ReminderKind
from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    from app.domain.weather import Place

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)


def says(text: str | None) -> Callable[[], Awaitable[str | None]]:
    async def source() -> str | None:
        return text

    return source


def anything(*sources: Callable[[], Awaitable[str | None]], **kwargs: object) -> AnythingToKnow:
    kwargs.setdefault("log", RecordingLogger())
    kwargs.setdefault("phrases", Phrases(lambda _n: 0))
    return AnythingToKnow(sources, **kwargs)  # type: ignore[arg-type]


class Kit:
    def __init__(self, tmp_path: Path) -> None:
        self.now = NOW
        self.state = InMemoryState()
        self.store = JsonReminderStore(tmp_path / "r.json")
        self.desk = NoticeDesk(
            self.state, lambda: self.now, None, talking=lambda: False, away=self._home
        )
        self.notices = HeldAndMissed(self.desk, self.store, lambda: self.now)

    async def _home(self) -> bool:
        return False

    async def miss(self, rid: str, text: str, at: datetime = NOW) -> None:
        await self.desk.missed(Reminder(rid, text, at, ReminderKind.REMINDER))

    async def hold(
        self, rid: str, text: str, *, ask: bool = False, expires: datetime | None = None
    ) -> None:
        await self.store.put(Reminder(rid, text, NOW, ReminderKind.REMINDER, expires, ask=ask))
        await self.desk.hold(rid)

    async def ask(self, *before: Callable[[], Awaitable[str | None]]) -> str:
        return await anything(*before, self.notices.read, said=self.notices.said).compose()

    async def left(self) -> list[str]:
        return [m.text for m in await self.desk.missed_items()]


async def test_nothing_to_say() -> None:
    assert await anything(says(None), says("")).compose() == "Nada fora do normal."


async def test_sources_are_said_in_order() -> None:
    assert await anything(says("Um."), says(None), says("Dois.")).compose() == "Um. Dois."


async def test_a_dead_or_slow_source_silences_only_itself() -> None:
    async def broken() -> str:
        raise OSError("segredo")

    async def stuck() -> str:
        await asyncio.sleep(60)
        return "tarde demais"

    log = RecordingLogger()
    it = anything(broken, says("Um."), stuck, log=log, timeout=0.01)
    assert await it.compose() == "Um."
    assert sorted(str(f["error"]) for _, _, f in log.events) == ["OSError", "TimeoutError"]
    assert "segredo" not in str(log.events)


async def test_missed_and_held_are_said_and_only_missed_are_cleared(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.miss("brief-1", "Bom dia")
    await kit.miss("auto-conta-1", "Vence hoje: Unimed.", NOW - timedelta(days=1))
    await kit.miss("week-1", "Relatório da semana.", NOW - timedelta(days=3))
    await kit.hold("say-x", "Levar o lixo")
    await kit.hold("auto-estudo-1", "Terminou: Go?", ask=True)  # asked when its time comes
    await kit.hold("brief-2", "Velho", expires=NOW)
    text = await kit.ask()
    assert text == (
        "Avisos que ficaram: Bom dia. Ontem: Vence hoje: Unimed. "
        "Dia 5: Relatório da semana. Levar o lixo."
    )
    assert await kit.left() == []
    assert await kit.desk.held() == {"say-x", "auto-estudo-1", "brief-2"}
    assert len(await kit.store.all()) == 3


async def test_what_the_limit_cuts_off_stays_missed(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.miss("brief-1", "a" * 290)
    await kit.miss("brief-2", "b" * 290)
    await kit.miss("brief-3", "c" * 290)
    await kit.miss("brief-4", "curto")
    text = await kit.ask()
    assert "a" * 290 in text
    assert "curto" in text  # a long one never blocks the short ones
    assert "c" * 290 not in text
    assert await kit.left() == ["c" * 290]


async def test_a_very_long_missed_notice_is_cut_on_a_word_and_counts_as_heard(
    tmp_path: Path,
) -> None:
    kit = Kit(tmp_path)
    await kit.miss("brief-1", "palavra " * 90)
    await kit.miss("brief-2", "curto")
    text = await kit.ask()
    assert text == f"Avisos que ficaram: curto. {' '.join(['palavra'] * 37)}."
    assert await kit.left() == []


async def test_a_failing_second_source_never_clears_more_than_was_said(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.miss("brief-1", "Bom dia")

    async def broken() -> str:
        raise OSError("down")

    assert await kit.ask(broken) == "Avisos que ficaram: Bom dia."
    assert await kit.left() == []
    await kit.miss("brief-2", "Outro")
    assert await anything(broken, said=kit.notices.said).compose() == "Nada fora do normal."
    assert await kit.left() == ["Outro"]


async def test_what_arrives_after_the_reading_is_kept(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.miss("brief-1", "Bom dia")

    async def late(text: str) -> None:
        await kit.miss("brief-2", "Chegou depois")
        await kit.notices.said(text)

    await anything(kit.notices.read, said=late).compose()
    assert await kit.left() == ["Chegou depois"]


async def test_a_muted_kind_says_nothing(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.miss("auto-conta-1", "Vence a conta.")
    await kit.hold("auto-tempo-1", "Vai chover.")
    await kit.desk.mute("conta", 30)
    await kit.desk.mute("tempo", 30)
    assert await kit.ask() == "Nada fora do normal."
    assert await kit.left() == ["Vence a conta."]
    assert await unless_muted(kit.desk, "conta", says("x"))() is None
    assert await unless_muted(kit.desk, "feriado", says("x"))() == "x"


async def test_an_entry_saved_without_its_kind_is_still_read(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.state.write("missed", {"items": [{"text": "Antigo", "at": NOW.isoformat()}]})
    assert await kit.ask() == "Avisos que ficaram: Antigo."
    assert await kit.left() == []


def diagnostics(*results: tuple[str, ProbeResult | None], now: datetime = NOW) -> Diagnostics:
    def spec(key: str, result: ProbeResult | None) -> CheckSpec:
        async def probe() -> ProbeResult:
            assert result is not None
            return result

        return CheckSpec(key, key.title(), "Área", "BYTE_X", None if result is None else probe)

    return Diagnostics(
        [spec(*r) for r in results],
        config_issues=(),
        runtime_issues=list,
        clock=lambda: now,
        monotonic=FakeClock(),
    )


async def test_broken_is_the_last_report_and_never_a_new_check() -> None:
    diag = diagnostics(("luz", ("error", "sem resposta")), ("off", None), ("host", ("error", "x")))
    source = broken_now(diag, lambda: NOW, skip={"host"})
    assert await source() is None  # nothing was checked yet, and this does not check
    await diag.run()
    assert await source() == "Com problema: Luz — sem resposta."


async def test_nothing_broken_or_a_stale_report_says_nothing() -> None:
    fine = diagnostics(("luz", ("ok", "")), ("off", None))
    await fine.run()
    assert await broken_now(fine, lambda: NOW)() is None
    old = diagnostics(("luz", ("error", "x")))
    await old.run()
    assert await broken_now(old, lambda: NOW + timedelta(hours=2))() is None


async def test_the_server_speaks_only_when_it_has_a_problem() -> None:
    text = await server_now(InMemoryHostStatus(), lambda: NOW)()
    assert text == "Servidor com problemas: o status do servidor está indisponível."


async def test_rain_only_from_now_on() -> None:
    async def home() -> Place:
        return GOIANIA

    class Wet(InMemoryWeather):
        chance = 80

        async def forecast(self, place: Place):  # type: ignore[no-untyped-def]
            found = await super().forecast(place)
            hours = tuple(
                replace(h, rain_chance=self.chance if h.time.hour == 17 else 0) for h in found.hours
            )
            days = (replace(found.days[0], rain_chance=self.chance), *found.days[1:])
            return replace(found, hours=hours, days=days)

    def at(hour: int) -> Callable[[], datetime]:
        return lambda: START.replace(hour=hour)

    wet = Wet()
    assert await rain_today(wet, home, at(9))() == (
        "Hoje, chance de chuva de 80 por cento, mais provável às 17 horas."
    )
    assert await rain_today(wet, home, at(19))() is None
    wet.chance = 30
    assert await rain_today(wet, home, at(9))() is None
    assert START.date() == FIRST_DAY


async def test_the_next_holiday_within_a_week() -> None:
    port = InMemoryHolidays([Holiday(date(2026, 12, 12), "Festa")])
    calendar = HolidayCalendar(port, InMemoryState(), lambda: NOW, RecordingLogger())
    assert await holiday_ahead(calendar, lambda: NOW)() == (
        "Próximo feriado: Festa, sábado, 12 de dezembro."
    )
    later = NOW - timedelta(days=10)
    calendar = HolidayCalendar(port, InMemoryState(), lambda: later, RecordingLogger())
    assert await holiday_ahead(calendar, lambda: later)() is None


async def test_a_question_nobody_heard_is_not_read_as_missed(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.desk.missed(
        Reminder("auto-habit-1", "Quer que eu faça?", NOW, ReminderKind.REMINDER, ask=True)
    )
    assert await kit.ask() == "Nada fora do normal."


async def test_a_long_missed_notice_does_not_cut_off_a_held_one(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    await kit.miss("brief-1", "a" * 690)
    await kit.hold("say-x", "Levar o lixo")
    assert "Levar o lixo." in await kit.ask()


async def test_the_nothing_new_line_varies() -> None:
    said = anything(says(None), phrases=Phrases(lambda n: n - 1))
    assert await said.compose() == PHRASES["nothing_new"][-1]
    assert await said.compose() == PHRASES["nothing_new"][-2]
