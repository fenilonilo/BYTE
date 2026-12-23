from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.in_memory_state import InMemoryState
from app.application.holiday_calendar import HolidayCalendar
from app.application.pending_actions import PendingActionStore
from app.application.scheduled_actions import ActionScheduler, run_actions
from app.application.tool_runner import ToolRunner
from app.application.tools.catalog import build_tool_registry
from app.domain.actions import Repeat, ScheduledAction
from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from pathlib import Path

SP = ZoneInfo("America/Sao_Paulo")
NOW = datetime(2026, 10, 23, 6, 50, tzinfo=SP)  # a Friday


class Stop(Exception):  # noqa: N818 - ends the endless loop in a test
    pass


class BrokenStore(InMemoryActions):
    async def all(self) -> tuple[ScheduledAction, ...]:
        raise OSError("disk")


class Env:
    def __init__(self, tmp_path: Path, announce: bool = False) -> None:
        self.now = NOW
        self.light = InMemoryLight(("sala", "quarto"))
        self.store = InMemoryActions()
        self.log = RecordingLogger()
        self.notices = JsonReminderStore(tmp_path / "r.json")
        self.registry = build_tool_registry(
            self.light,
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
        )
        self.runner = ToolRunner(self.registry, PendingActionStore(FakeClock()), self.log)
        self.scheduler = ActionScheduler(
            self.store, self.runner, lambda: self.now, self.log, self.notices if announce else None
        )

    async def add(
        self,
        aid: str,
        at: datetime = NOW,
        tool: str = "set_light",
        device: str = "sala",
        repeat: Repeat = Repeat.NONE,
    ) -> None:
        args = {"name": device, "power": True}
        await self.store.put(ScheduledAction(aid, tool, args, at, f"luz {device}", repeat))

    async def on(self, device: str) -> bool:
        return (await self.light.get_state(device)).power


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


@pytest.mark.unit
async def test_fires_due_and_leaves_future_ones(env: Env) -> None:
    await env.add("due")
    await env.add("later", NOW + timedelta(minutes=1), device="quarto")
    await env.scheduler.tick()
    assert await env.on("sala")
    assert not await env.on("quarto")
    assert [a.id for a in await env.store.all()] == ["later"]  # one-shot removed
    assert "actions.fired" in env.log.names()


@pytest.mark.unit
async def test_recurring_moves_to_the_next_valid_day(env: Env) -> None:
    await env.add("wk", repeat=Repeat.WEEKDAYS)
    await env.scheduler.tick()
    (left,) = await env.store.all()
    assert left.at == datetime(2026, 10, 26, 6, 50, tzinfo=SP)  # Friday -> Monday
    assert await env.on("sala")
    await env.scheduler.tick()  # not due again until Monday
    assert (await env.store.all())[0].at == left.at


@pytest.mark.unit
async def test_stale_action_is_never_fired_late(env: Env) -> None:
    await env.add("old", NOW - timedelta(hours=3), repeat=Repeat.DAILY)
    await env.add("gone", NOW - timedelta(minutes=11))
    await env.scheduler.tick()
    assert not await env.on("sala")
    (left,) = await env.store.all()
    assert left.id == "old"
    assert left.at == datetime(2026, 10, 24, 3, 50, tzinfo=SP)  # still in the future
    assert env.log.names().count("actions.skipped_stale") == 2


@pytest.mark.unit
async def test_ten_minutes_late_still_fires(env: Env) -> None:
    await env.add("edge", NOW - timedelta(minutes=10))
    await env.scheduler.tick()
    assert await env.on("sala")


@pytest.mark.unit
async def test_failing_tool_does_not_stop_the_others(env: Env) -> None:
    await env.add("bad", NOW - timedelta(seconds=2), device="fantasma")
    await env.add("ok", NOW - timedelta(seconds=1))
    await env.scheduler.tick()
    assert await env.on("sala")
    assert await env.store.all() == ()


@pytest.mark.unit
async def test_a_tool_that_raises_is_logged_and_skipped(env: Env) -> None:
    await env.add("a", NOW - timedelta(seconds=2))
    await env.add("b", NOW - timedelta(seconds=1))

    async def boom(*_: object, **__: object) -> None:
        raise RuntimeError("x")

    env.scheduler._runner.run = boom  # type: ignore[method-assign]
    await env.scheduler.tick()
    assert env.log.names().count("actions.failed") == 2


@pytest.mark.unit
async def test_announce_puts_a_notice_in_the_reminder_store(tmp_path: Path) -> None:
    env = Env(tmp_path, announce=True)
    await env.add("a")
    await env.scheduler.tick()
    (notice,) = await env.notices.all()
    assert notice.text == "luz sala, como pedido."
    assert not notice.is_owned  # hidden from the owner's reminder list
    assert notice.expires_at is not None


@pytest.mark.unit
async def test_no_notice_when_the_tool_failed(tmp_path: Path) -> None:
    env = Env(tmp_path, announce=True)
    await env.add("a", device="fantasma")
    await env.scheduler.tick()
    assert await env.notices.all() == ()


@pytest.mark.unit
async def test_loop_survives_a_failing_store() -> None:
    log = RecordingLogger()
    ticks = 0

    async def sleep(_: float) -> None:
        nonlocal ticks
        ticks += 1
        if ticks == 2:
            raise Stop

    scheduler = ActionScheduler(
        BrokenStore(),
        ToolRunner(
            build_tool_registry(
                InMemoryLight(),
                InMemoryClimate(),
                InMemoryMusic(),
                InMemoryCalendar(),
                InMemoryExpenses(),
            ),
            PendingActionStore(FakeClock()),
            log,
        ),
        lambda: NOW,
        log,
    )
    with pytest.raises(Stop):
        await run_actions(scheduler, log, sleep=sleep)
    assert ticks == 2
    assert log.names().count("actions.loop_failed") == 2


def with_holidays(env: Env, state: InMemoryState | None = None) -> HolidayCalendar:
    calendar = HolidayCalendar(
        InMemoryHolidays(), state or InMemoryState(), lambda: env.now, env.log
    )
    env.scheduler = ActionScheduler(
        env.store, env.runner, lambda: env.now, env.log, holidays=calendar
    )
    return calendar


@pytest.mark.unit
async def test_a_skipped_day_moves_the_weekdays_action_without_running_it(env: Env) -> None:
    calendar = with_holidays(env)
    await calendar.skip(NOW.date())
    await env.add("wk", repeat=Repeat.WEEKDAYS)
    await env.add("daily", repeat=Repeat.DAILY, device="quarto")
    await env.scheduler.tick()
    assert not await env.on("sala")
    assert await env.on("quarto")  # only "dias úteis" is skipped
    moved = next(a for a in await env.store.all() if a.id == "wk")
    assert moved.at == datetime(2026, 10, 26, 6, 50, tzinfo=SP)
    assert "actions.skipped_holiday" in env.log.names()


@pytest.mark.unit
async def test_the_local_due_date_decides_not_the_day_of_the_tick(env: Env) -> None:
    calendar = with_holidays(env)
    await calendar.skip(NOW.date())
    env.now = datetime(2026, 10, 24, 0, 1, tzinfo=SP)
    due = datetime(2026, 10, 23, 23, 58, tzinfo=SP).astimezone(ZoneInfo("UTC"))
    await env.add("late", due, repeat=Repeat.WEEKDAYS)
    await env.scheduler.tick()
    assert not await env.on("sala")


@pytest.mark.unit
async def test_an_unreadable_skip_list_lets_the_action_run(env: Env) -> None:
    class Broken(InMemoryState):
        async def read(self, key: str) -> dict[str, object]:
            raise OSError("disk")

    with_holidays(env, Broken())
    await env.add("wk", repeat=Repeat.WEEKDAYS)
    await env.scheduler.tick()
    assert await env.on("sala")
