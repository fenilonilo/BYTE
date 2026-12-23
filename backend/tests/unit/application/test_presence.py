from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_state import InMemoryState
from app.application import presence as presence_module
from app.application.presence import Presence
from app.domain.exceptions import StateError
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)


class State(InMemoryState):
    broken = False
    stuck: asyncio.Event | None = None
    stuck_write: asyncio.Event | None = None

    async def read(self, key: str) -> dict[str, object]:
        if self.broken:
            raise StateError("disk")
        if self.stuck is not None:
            await self.stuck.wait()
        return await super().read(key)

    async def write(self, key: str, value: Mapping[str, object]) -> None:
        if self.broken:
            raise StateError("disk")
        if self.stuck_write is not None:
            await self.stuck_write.wait()
        await asyncio.sleep(0)  # a real store yields here
        await super().write(key, value)


class World:
    def __init__(self) -> None:
        self.now = NOW
        self.state = State()
        self.log = RecordingLogger()
        self.presence = self.boot()

    def boot(self) -> Presence:
        return Presence(self.state, lambda: self.now, self.log)


@pytest.mark.unit
async def test_unknown_counts_as_home() -> None:
    w = World()
    assert await w.presence.current() is None
    assert not await w.presence.away()
    assert not await w.presence.report("home")
    assert await World().presence.report("away")


@pytest.mark.unit
async def test_only_a_change_counts_and_since_keeps_its_time() -> None:
    w = World()
    assert await w.presence.report("away")
    w.now = NOW + 20 * HOUR
    assert not await w.presence.report("away")
    w.now = NOW + 30 * HOUR  # the repeat renewed the 24 h
    assert await w.presence.away()
    assert await w.presence.current() == ("away", NOW)
    assert await w.presence.report("home")
    assert await w.presence.current() == ("home", w.now)


@pytest.mark.unit
async def test_a_report_older_than_a_day_counts_as_home() -> None:
    w = World()
    await w.presence.report("away")
    w.now = NOW + 24 * HOUR
    assert await w.presence.away()
    w.now = NOW + 25 * HOUR
    assert not await w.presence.away()
    assert await w.presence.current() is None
    assert not await w.presence.report("home")  # not an arrival
    w.now = NOW + 60 * HOUR
    await w.presence.report("away")
    w.now = NOW + 90 * HOUR
    assert await w.presence.report("away")  # a departure again
    assert await w.presence.current() == ("away", w.now)


@pytest.mark.unit
async def test_it_survives_a_restart_and_stores_only_state_and_times() -> None:
    w = World()
    await w.presence.report("away")
    assert await w.boot().away()
    assert set(await w.state.read("presence")) == {"state", "since", "seen"}


@pytest.mark.unit
async def test_two_reports_at_once_are_one_change() -> None:
    w = World()
    results = await asyncio.gather(w.presence.report("away"), w.presence.report("away"))
    assert sorted(results) == [False, True]


@pytest.mark.unit
async def test_a_broken_store_is_not_away_but_fails_the_report() -> None:
    w = World()
    w.state.broken = True
    assert not await w.presence.away()
    assert w.log.events == [("error", "presence.read_failed", {"error": "StateError"})]
    with pytest.raises(StateError):
        await w.presence.report("away")


@pytest.mark.unit
async def test_a_hung_store_is_not_away(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(presence_module, "READ_TIMEOUT", 0.01)
    w = World()
    w.state.stuck = asyncio.Event()
    assert not await w.presence.away()


@pytest.mark.unit
async def test_away_answers_while_a_report_is_stuck() -> None:
    w = World()
    await w.presence.report("away")
    w.state.stuck_write = asyncio.Event()
    report = asyncio.create_task(w.presence.report("home"))
    await asyncio.sleep(0)
    assert await w.presence.away()
    w.state.stuck_write.set()
    assert await report


@pytest.mark.unit
@pytest.mark.parametrize(
    "stored",
    [
        {"state": "away"},
        {"state": "away", "since": "x", "seen": "x"},
        {"state": "away", "since": "2026-12-23T12:00:00", "seen": "2026-12-23T12:00:00"},
        {"state": "gym", "since": NOW.isoformat(), "seen": NOW.isoformat()},
    ],
)
async def test_bad_stored_content_is_unknown(stored: dict[str, object]) -> None:
    w = World()
    await w.state.write("presence", stored)
    assert not await w.presence.away()
    assert await w.presence.report("away")
    assert await w.presence.away()


@pytest.mark.unit
async def test_a_bad_callback_neither_stops_nor_delays_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(presence_module, "CALLBACK_TIMEOUT", 0.05)
    w = World()
    got: list[bool] = []
    hung = asyncio.Event()

    async def hangs(arrived: bool) -> None:
        await hung.wait()

    async def fails(arrived: bool) -> None:
        raise RuntimeError("secret")

    async def works(arrived: bool) -> None:
        got.append(arrived)

    for callback in (hangs, fails, works):
        w.presence.on_change(callback)
    await w.presence.announce(True)
    await asyncio.sleep(0.01)
    assert got == [True]
    await asyncio.sleep(0.1)
    errors = sorted(str(fields["error"]) for _, _, fields in w.log.events)
    assert errors == ["RuntimeError", "TimeoutError"]
    assert w.log.names() == ["presence.callback_failed"] * 2
