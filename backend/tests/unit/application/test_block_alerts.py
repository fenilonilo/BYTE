from __future__ import annotations

import asyncio
from datetime import datetime, time

import pytest

from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_plans import InMemoryPlans
from app.adapters.memory.in_memory_scenes import InMemoryScenes
from app.adapters.memory.in_memory_state import InMemoryState
from app.application.block_alerts import BlockAlerts, run_block_alerts
from app.application.holiday_calendar import HolidayCalendar
from app.application.tool_runner import ToolRunner
from app.domain.exceptions import PlanError, ReminderNotFoundError
from app.domain.plans import BlockAlert
from app.domain.reminders import Reminder, ReminderKind
from app.domain.scenes import Scene, SceneStep
from app.domain.tools import ToolCall, ToolResult
from app.ports.reminders import ReminderStorePort
from tests.fakes.logger import RecordingLogger
from tests.fakes.plans import GO, RUN

pytestmark = pytest.mark.unit

ALERTS = (
    BlockAlert("go", time(18, 55), frozenset({0, 1, 2, 3, 4})),
    BlockAlert("corrida", time(17, 55), frozenset({0, 2, 4})),
)
TUESDAY = datetime(2026, 12, 8, 18, 55)  # Dia 7
MONDAY_RUN = datetime(2026, 12, 7, 17, 55)  # week 2


class Store(ReminderStorePort):
    def __init__(self) -> None:
        self.items: dict[str, Reminder] = {}

    async def all(self) -> tuple[Reminder, ...]:
        return tuple(self.items.values())

    async def put(self, reminder: Reminder) -> None:
        self.items[reminder.id] = reminder

    async def remove(self, reminder_id: str) -> None:
        if self.items.pop(reminder_id, None) is None:
            raise ReminderNotFoundError(reminder_id)


class Runner(ToolRunner):
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[ToolCall] = []
        self.fail = fail

    async def run(
        self, call: ToolCall, conversation_id: str, segment: str | None, *, panel: bool = False
    ) -> ToolResult:
        self.calls.append(call)
        if self.fail:
            raise RuntimeError("boom")
        return ToolResult(call.id, "ok")


def make(
    now: datetime,
    plans: InMemoryPlans | None = None,
    runner: Runner | None = None,
    scenes: InMemoryScenes | None = None,
) -> tuple[BlockAlerts, Store, RecordingLogger]:
    store, log = Store(), RecordingLogger()
    plans = plans or InMemoryPlans({"go": GO, "corrida": RUN})
    alerts = BlockAlerts(ALERTS, plans, store, lambda: now, log, scenes=scenes, runner=runner)
    return alerts, store, log


async def test_go_alert_speaks_once_with_a_hidden_id() -> None:
    alerts, store, _ = make(TUESDAY)
    await alerts.tick()
    await alerts.tick()
    (reminder,) = store.items.values()
    assert reminder.id == "block-go-2026-12-08"
    assert reminder.text == "Go em 5 minutos: dia 7, contapalavras."
    assert not reminder.is_owned
    assert reminder.expires_at is not None


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 12, 8, 18, 54),  # before
        datetime(2026, 12, 8, 19, 6),  # after the window
        datetime(2026, 12, 12, 18, 55),  # Saturday
    ],
)
async def test_not_outside_the_window_or_weekday(now: datetime) -> None:
    alerts, store, _ = make(now)
    await alerts.tick()
    assert not store.items


async def test_corrida_alert_and_holiday() -> None:
    alerts, store, _ = make(MONDAY_RUN)
    await alerts.tick()
    assert store.items["block-corrida-2026-12-07"].text.startswith("Corrida em 5 minutos: semana 2")
    alerts, store, _ = make(datetime(2026, 12, 25, 17, 55))  # Friday, holiday
    await alerts.tick()
    assert not store.items


async def test_no_card_means_no_alert() -> None:
    alerts, store, _ = make(datetime(2026, 12, 11, 18, 55))  # Friday, no Go card in the fixture
    await alerts.tick()
    assert not store.items


async def test_scene_runs_when_it_exists_else_skipped() -> None:
    runner = Runner()
    scenes = InMemoryScenes()
    await scenes.put(Scene("Estudo", (SceneStep("show_weather", {}),)))
    alerts, _, _ = make(TUESDAY, runner=runner, scenes=scenes)
    await alerts.tick()
    assert [(c.name, c.arguments) for c in runner.calls] == [("run_scene", '{"name": "Estudo"}')]

    runner = Runner()
    alerts, _, _ = make(MONDAY_RUN, runner=runner, scenes=scenes)  # no "corrida" scene
    await alerts.tick()
    assert runner.calls == []


async def test_scene_failure_keeps_the_alert() -> None:
    scenes = InMemoryScenes()
    await scenes.put(Scene("estudo", (SceneStep("show_weather", {}),)))
    alerts, store, log = make(TUESDAY, runner=Runner(fail=True), scenes=scenes)
    await alerts.tick()
    assert "block-go-2026-12-08" in store.items
    assert "block_alert.scene_failed" in log.names()


async def test_plan_failure_is_retried_in_the_window() -> None:
    plans = InMemoryPlans({})
    alerts, store, log = make(TUESDAY, plans=plans)
    await alerts.tick()
    assert not store.items
    assert "block_alert.failed" in log.names()
    plans.texts["go"] = GO
    await alerts.tick()
    assert "block-go-2026-12-08" in store.items


async def test_already_stored_is_not_repeated() -> None:
    alerts, store, _ = make(TUESDAY)
    await store.put(Reminder("block-go-2026-12-08", "x", TUESDAY, ReminderKind.REMINDER))
    await alerts.tick()
    assert store.items["block-go-2026-12-08"].text == "x"


async def test_loop_survives_a_failing_tick() -> None:
    class Boom(BlockAlerts):
        async def tick(self) -> None:
            raise PlanError("x")

    log = RecordingLogger()
    boom = Boom((), InMemoryPlans({}), Store(), lambda: TUESDAY, log)
    sleeps = 0

    async def sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_block_alerts(boom, log, sleep=sleep)
    assert log.names() == ["block_alerts.loop_failed"] * 2


async def test_a_holiday_silences_the_alert_and_the_scene() -> None:
    log, store, runner, scenes = RecordingLogger(), Store(), Runner(), InMemoryScenes()
    await scenes.put(Scene("estudo", (SceneStep("show_weather", {}),)))
    calendar = HolidayCalendar(InMemoryHolidays(), InMemoryState(), lambda: TUESDAY, log)
    await calendar.teach(TUESDAY.date(), "Padroeira", yearly=False)
    plans = InMemoryPlans({"go": GO})
    alerts = BlockAlerts(
        ALERTS,
        plans,
        store,
        lambda: TUESDAY,
        log,
        scenes=scenes,
        runner=runner,
        holidays=calendar,
    )
    await alerts.tick()
    assert not store.items
    assert runner.calls == []
