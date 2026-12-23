from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_state import InMemoryState
from app.application import diagnostic_probes as probes
from app.application.briefing import SECTION_TIMEOUT
from app.application.diagnostics import CHECK_TIMEOUT_SECONDS
from app.application.holiday_calendar import FETCH_WAIT, HolidayCalendar
from app.domain.exceptions import StateError
from app.domain.holidays import Holiday
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.unit

NATAL = Holiday(date(2026, 12, 25), "Natal")
ANO_NOVO = Holiday(date(2027, 1, 1), "Confraternização mundial")


class UnreadableState(InMemoryState):
    """Only what the owner typed cannot be read."""

    def __init__(self) -> None:
        super().__init__()
        self.written: list[str] = []

    async def read(self, key: str) -> dict[str, object]:
        if key != "holidays_national":
            raise StateError("disk")
        return await super().read(key)

    async def write(self, key: str, value: Mapping[str, object]) -> None:
        self.written.append(key)
        await super().write(key, value)


class Setup:
    def __init__(self, now: datetime = datetime(2026, 12, 23, 9, 0)) -> None:
        self.now = now
        self.port = InMemoryHolidays([NATAL, ANO_NOVO])
        self.state = InMemoryState()
        self.log = RecordingLogger()
        self.calendar = self.make()

    def make(self) -> HolidayCalendar:
        return HolidayCalendar(self.port, self.state, lambda: self.now, self.log)


async def test_national_holidays_are_fetched_once_and_survive_a_restart() -> None:
    it = Setup()
    assert await it.calendar.on(NATAL.day) == NATAL
    assert await it.calendar.on(date(2026, 12, 24)) is None
    assert it.port.calls == [2026]
    it.port.down = True
    assert await it.make().on(NATAL.day) == NATAL
    assert it.port.calls == [2026]


async def test_offline_first_run_never_raises_and_retries_after_an_hour() -> None:
    it = Setup()
    it.port.down = True
    assert await it.calendar.on(NATAL.day) is None
    assert await it.calendar.next(7) is None
    it.now += timedelta(minutes=59)
    assert await it.calendar.on(NATAL.day) is None
    assert it.port.calls.count(2026) == 1
    assert "holidays.fetch_failed" in it.log.names()
    it.port.down = False
    it.now += timedelta(minutes=2)
    assert await it.calendar.on(NATAL.day) == NATAL


async def test_a_cancelled_fetch_still_backs_off() -> None:
    it = Setup()

    async def hang(year: int) -> tuple[Holiday, ...]:
        it.port.calls.append(year)
        await asyncio.Event().wait()
        return ()

    it.port.national = hang  # type: ignore[method-assign]
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(it.calendar.on(NATAL.day), 0.01)
    assert await it.calendar.on(NATAL.day) is None
    assert it.port.calls == [2026]


async def test_next_crosses_the_year_and_excludes_today() -> None:
    it = Setup(datetime(2026, 12, 25, 9, 0))
    assert await it.calendar.next(7) == ANO_NOVO  # exactly 7 days ahead
    assert await it.calendar.next(6) is None
    assert sorted(it.port.calls) == [2026, 2027]


async def test_teach_once_or_every_year_and_replace_by_name() -> None:
    it = Setup()
    await it.calendar.teach(date(2027, 3, 10), "Padroeira", yearly=False)
    assert await it.calendar.on(date(2028, 3, 10)) is None
    await it.calendar.teach(date(2027, 3, 11), "padroeira", yearly=True)
    assert await it.calendar.on(date(2027, 3, 10)) is None
    assert await it.calendar.on(date(2028, 3, 11)) == Holiday(date(2028, 3, 11), "padroeira")


async def test_29_february_every_year_falls_on_the_28th_elsewhere() -> None:
    it = Setup()
    await it.calendar.teach(date(2028, 2, 29), "Bissexto", yearly=True)
    assert await it.calendar.on(date(2027, 2, 28)) is not None
    assert await it.calendar.on(date(2028, 2, 29)) is not None
    assert await it.calendar.on(date(2028, 2, 28)) is None


async def test_only_taught_holidays_are_forgotten() -> None:
    it = Setup()
    await it.calendar.teach(date(2027, 3, 10), "Padroeira", yearly=True)
    assert await it.calendar.forget("PADROEIRA") is True
    assert await it.calendar.on(date(2027, 3, 10)) is None
    assert await it.calendar.forget("Natal") is False


async def test_upcoming_is_sorted_and_includes_today() -> None:
    it = Setup(datetime(2026, 12, 25, 9, 0))
    await it.calendar.teach(date(2026, 12, 28), "Ponte", yearly=False)
    names = [h.name for h in await it.calendar.upcoming(30)]
    assert names == ["Natal", "Ponte", "Confraternização mundial"]


async def test_skips_are_state_only_and_past_ones_are_purged() -> None:
    it = Setup()
    await it.calendar.skip(date(2026, 12, 24))
    it.now = datetime(2026, 12, 26, 9, 0)
    await it.calendar.skip(date(2026, 12, 28))
    assert await it.calendar.skipped(date(2026, 12, 28))
    assert not await it.calendar.skipped(date(2026, 12, 24))
    assert it.port.calls == []


async def test_an_unreadable_state_reads_as_nothing_and_is_never_overwritten() -> None:
    it = Setup()
    state = UnreadableState()
    calendar = HolidayCalendar(it.port, state, lambda: it.now, it.log)
    assert await calendar.skipped(NATAL.day) is False
    assert await calendar.on(NATAL.day) == NATAL  # the national ones still answer
    with pytest.raises(StateError):
        await calendar.teach(NATAL.day, "x", yearly=False)
    with pytest.raises(StateError):
        await calendar.skip(NATAL.day)
    assert "holidays.failed" in it.log.names()
    assert state.written == ["holidays_national"]


async def test_malformed_state_is_not_a_holiday() -> None:
    it = Setup()
    it.port.down = True
    await it.state.write("holidays_taught", {"items": "x"})
    await it.state.write("holidays_national", {"2026": [["nope"]]})
    await it.state.write("holidays_skipped", {"days": 3})
    assert await it.calendar.on(NATAL.day) is None
    assert await it.calendar.skipped(NATAL.day) is False


async def test_two_years_are_fetched_at_the_same_time() -> None:
    it = Setup()
    asked: list[int] = []
    both = asyncio.Event()

    async def together(year: int) -> tuple[Holiday, ...]:
        asked.append(year)
        if len(asked) == 2:
            both.set()
        await both.wait()
        return (NATAL,) if year == 2026 else (ANO_NOVO,)

    it.port.national = together  # type: ignore[method-assign]
    assert await asyncio.wait_for(it.calendar.upcoming(30), 1) == (NATAL, ANO_NOVO)
    assert set(await it.state.read("holidays_national")) == {"2026", "2027"}


async def test_a_hanging_source_gives_up_before_its_callers_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.application.holiday_calendar.FETCH_WAIT", 0.01)
    it = Setup()

    async def hang(year: int) -> tuple[Holiday, ...]:
        await asyncio.Event().wait()
        return ()

    it.port.national = hang  # type: ignore[method-assign]
    await it.calendar.teach(date(2026, 12, 24), "Ponte", yearly=False)
    found = await asyncio.wait_for(it.calendar.upcoming(7), 1)
    assert [h.name for h in found] == ["Ponte"]
    it.now += timedelta(hours=2)
    probe = probes.holidays(it.calendar, lambda: it.now)
    assert (await asyncio.wait_for(probe(), 1))[0] == "degraded"


def test_the_fetch_gives_up_before_the_five_second_callers() -> None:
    assert min(CHECK_TIMEOUT_SECONDS, SECTION_TIMEOUT) > FETCH_WAIT


async def test_ready_tells_whether_a_year_is_loaded() -> None:
    it = Setup()
    it.port.down = True
    assert await it.calendar.ready(2026) is False
    it.now += timedelta(hours=2)
    it.port.down = False
    assert await it.calendar.ready(2026) is True
