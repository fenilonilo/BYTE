from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_plans import InMemoryPlans
from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.adapters.memory.in_memory_scenes import InMemoryScenes
from app.adapters.memory.in_memory_state import InMemoryState
from app.adapters.memory.in_memory_weather import GOIANIA, InMemoryWeather
from app.adapters.memory.unavailable import UnavailableHolidays
from app.application.holiday_calendar import HolidayCalendar
from app.application.notice_desk import NoticeDesk
from app.application.proactive import Trigger, run_proactive
from app.application.questions import Question, Questions
from app.application.tool_runner import ToolRunner
from app.application.triggers import BillDue, BlockDone, HolidayEve, PresenceActions, RunWeather
from app.domain.actions import Repeat, ScheduledAction
from app.domain.climate import ClimateChange, ClimateState
from app.domain.exceptions import ReminderNotFoundError
from app.domain.finance import Bill
from app.domain.plans import BlockAlert
from app.domain.reminders import Reminder, ReminderKind
from app.domain.routine import RoutineTask
from app.domain.scenes import Scene, SceneStep
from app.domain.tools import ToolCall, ToolResult
from app.domain.weather import Forecast, HourlyPoint, Place
from app.ports.reminders import ReminderStorePort
from tests.fakes.logger import RecordingLogger
from tests.fakes.plans import RUN
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.unit

MINUTE = timedelta(minutes=1)
TUESDAY = date(2026, 12, 8)
MONDAY = date(2026, 12, 7)  # week 2 of the run plan


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), UTC)


class Store(ReminderStorePort):
    def __init__(self) -> None:
        self.items: dict[str, Reminder] = {}
        self.fail = False

    async def all(self) -> tuple[Reminder, ...]:
        return tuple(self.items.values())

    async def put(self, reminder: Reminder) -> None:
        if self.fail:
            raise OSError("disk")
        self.items[reminder.id] = reminder

    async def remove(self, reminder_id: str) -> None:
        if self.items.pop(reminder_id, None) is None:
            raise ReminderNotFoundError(reminder_id)


class Rig:
    """One clock over the desk, the questions, the store and the loop."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.state = InMemoryState()
        self.store = Store()
        self.log = RecordingLogger()
        self.desk = NoticeDesk(self.state, self.clock, None, talking=lambda: False, away=self._home)
        self.questions = Questions(self.state, self.clock)

    def clock(self) -> datetime:
        return self.now

    async def _home(self) -> bool:
        return False

    async def tick(self, *triggers: Trigger) -> None:
        """One pass of the loop."""

        async def stop(_: float) -> None:
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await run_proactive(
                triggers,
                self.store,
                self.desk,
                self.log,
                questions=self.questions,
                clock=self.clock,
                sleep=stop,
            )

    @property
    def said(self) -> list[Reminder]:
        return list(self.store.items.values())


def calendar_for(rig: Rig) -> HolidayCalendar:
    return HolidayCalendar(InMemoryHolidays(), rig.state, rig.clock, rig.log)


# --- the loop


class Fixed(Trigger):
    def __init__(self, kind: str, reminder: Reminder | None = None, delay: float = 0) -> None:
        self.kind = kind
        self.reminder = reminder
        self.delay = delay
        self.checks = 0

    async def check(self, now: datetime) -> Reminder | None:
        self.checks += 1
        await asyncio.sleep(self.delay)
        if self.reminder is None:
            raise RuntimeError("down")
        return self.reminder


def bill_reminder(rid: str = "auto-conta-x") -> Reminder:
    return Reminder(rid, "Conta.", at(TUESDAY, 18), ReminderKind.REMINDER)


async def test_a_broken_or_slow_trigger_silences_only_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.application.proactive.TRIGGER_TIMEOUT", 0.01)
    rig = Rig(at(TUESDAY, 18))
    slow = Fixed("tempo", bill_reminder("auto-tempo-x"), delay=1)
    await rig.tick(Fixed("estudo"), slow, Fixed("conta", bill_reminder()))
    assert [r.id for r in rig.said] == ["auto-conta-x"]
    assert rig.log.names().count("proactive.failed") == 2


async def test_a_muted_kind_is_not_even_checked() -> None:
    rig = Rig(at(TUESDAY, 18))
    await rig.desk.mute("conta", 30)
    trigger = Fixed("conta", bill_reminder())
    await rig.tick(trigger)
    assert trigger.checks == 0
    assert rig.said == []


async def test_a_fired_id_stays_fired_for_seven_days_even_after_a_restart() -> None:
    rig = Rig(at(TUESDAY, 18))
    await rig.tick(Fixed("conta", bill_reminder()))
    rig.store.items.clear()  # delivered
    await rig.tick(Fixed("conta", bill_reminder()))
    assert rig.said == []
    rig.now += timedelta(days=8)
    await rig.desk.remember_fired("auto-conta-other")
    assert not await rig.desk.fired("auto-conta-x")


# --- study block


def study(*tasks: RoutineTask) -> InMemoryRoutine:
    return InMemoryRoutine(tasks)


def task(  # noqa: PLR0917
    tid: str = "t1",
    start: str = "19:00",
    title: str = "Go, dia 12",
    kind: str = "Go",
    status: str = "Planejada",
    day: date = TUESDAY,
    minutes: int | None = 60,
) -> RoutineTask:
    return RoutineTask(day, start, minutes, title, kind, status, "", "", tid)


class CountingRoutine(InMemoryRoutine):
    reads = 0
    broken = False

    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        self.reads += 1
        if self.broken:
            raise RuntimeError("down")
        return await super().tasks(start, end)


def block_done(
    rig: Rig, routine: InMemoryRoutine, holidays: HolidayCalendar | None = None
) -> BlockDone:
    trigger = BlockDone(routine, routine, rig.questions, holidays or calendar_for(rig))
    rig.questions.register("estudo", trigger.answer)
    return trigger


async def test_study_block_asks_five_minutes_after_its_end() -> None:
    rig = Rig(at(TUESDAY, 20, 4))
    trigger = block_done(rig, study(task()))
    await rig.tick(trigger)
    assert rig.said == []
    rig.now = at(TUESDAY, 20, 9)  # the reading is cached for 5 minutes
    await rig.tick(trigger)
    (reminder,) = rig.said
    assert reminder.id == "auto-estudo-2026-12-08-t1"
    assert reminder.text == "Terminou: Go, dia 12?"
    assert reminder.ask
    assert reminder.expires_at == rig.now + timedelta(hours=2)


async def test_study_block_is_silent_on_the_holiday_of_the_task() -> None:
    rig = Rig(at(TUESDAY, 0, 10))
    holidays = calendar_for(rig)
    await holidays.teach(MONDAY, "Padroeira", yearly=False)
    late = task(day=MONDAY, start="23:00")  # ended at 00:00, on a day that is no holiday
    await rig.tick(block_done(rig, study(late), holidays))
    assert rig.said == []


async def test_study_block_asks_when_the_holiday_source_is_down() -> None:
    rig = Rig(at(TUESDAY, 20, 9))
    holidays = HolidayCalendar(UnavailableHolidays(), rig.state, rig.clock, rig.log)
    await rig.tick(block_done(rig, study(task()), holidays))
    assert len(rig.said) == 1


@pytest.mark.parametrize(
    "block",
    [
        task(status="Feita"),
        task(kind="Saúde", title="Academia"),
        task(kind="Saúde", title="Alongar o gogó"),
        task(start=""),
        task(start="25:00"),
        task(minutes=None),
        task(start="18:00"),  # ended 65 minutes ago
    ],
)
async def test_study_block_leaves_other_tasks_alone(block: RoutineTask) -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    await rig.tick(block_done(rig, study(block)))
    assert rig.said == []


async def test_study_block_takes_estud_in_the_title_and_only_the_latest_one() -> None:
    rig = Rig(at(TUESDAY, 20, 10))
    early = task("a", "18:45", "Go")
    late = task("b", "19:00", "Estudar AWS", "Entrevista", status="")
    await rig.tick(block_done(rig, study(early, late)))
    assert [r.id for r in rig.said] == ["auto-estudo-2026-12-08-b"]


async def test_study_block_that_crosses_midnight() -> None:
    rig = Rig(at(TUESDAY + timedelta(days=1), 0, 10))
    await rig.tick(block_done(rig, study(task(start="23:00"))))
    assert [r.id for r in rig.said] == ["auto-estudo-2026-12-08-t1"]


async def test_study_block_is_not_asked_twice_and_the_answer_survives_the_next_pass() -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    routine = study(task())
    trigger = block_done(rig, routine)
    await rig.tick(trigger)
    await rig.questions.delivered(rig.said[0].id)
    rig.store.items.clear()
    await rig.tick(block_done(rig, routine))  # fresh objects over the same state
    assert rig.said == []
    assert await rig.questions.answer("minima") == "Go, dia 12: Mínima."
    assert routine.items["t1"].status == "Mínima"


async def test_study_block_source_down_is_read_again_only_after_five_minutes() -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    routine = CountingRoutine([task()])
    routine.broken = True
    trigger = block_done(rig, routine)
    await rig.tick(trigger)
    rig.now += MINUTE
    await rig.tick(trigger)
    assert (rig.said, routine.reads) == ([], 1)
    routine.broken = False
    rig.now += 4 * MINUTE
    await rig.tick(trigger)
    assert len(rig.said) == 1


async def test_a_failed_ask_puts_nothing_and_tries_again() -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    routine = CountingRoutine([task()])
    trigger = block_done(rig, routine)
    ask = rig.questions.ask

    async def fail(*_: object) -> None:
        raise OSError("disk")

    rig.questions.ask = fail  # type: ignore[method-assign]
    await rig.tick(trigger)
    assert rig.said == []
    rig.questions.ask = ask  # type: ignore[method-assign]
    rig.now += MINUTE
    await rig.tick(trigger)
    assert (len(rig.said), routine.reads) == (1, 1)


@pytest.mark.parametrize(
    ("option", "status", "reply"),
    [
        ("sim", "Feita", "Go, dia 12: Feita."),
        ("minima", "Mínima", "Go, dia 12: Mínima."),
        ("nao", "Planejada", "Certo, deixo como está."),
    ],
)
async def test_study_answer(option: str, status: str, reply: str) -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    routine = study(task())
    trigger = block_done(rig, routine)
    assert await trigger.answer({"task": "t1", "day": "2026-12-08"}, option) == reply
    assert routine.items["t1"].status == status


async def test_study_answer_looks_at_the_present_state_first() -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    trigger = block_done(rig, study(task(status="Furou")))
    data = {"task": "t1", "day": "2026-12-08"}
    assert await trigger.answer(data, "sim") == "Go, dia 12 já está como Furou."
    assert "Não achei" in await trigger.answer({**data, "task": "gone"}, "sim")


# --- run weather

RUN_ALERT = BlockAlert("corrida", time(17, 55), frozenset({0, 2, 4}))


class Weather(InMemoryWeather):
    def __init__(self, rain: int = 0, uv: float = 0, hour: int = 18) -> None:
        super().__init__()
        self.rain, self.uv, self.hour = rain, uv, hour
        self.reads = 0
        self.broken = False

    async def forecast(self, place: Place) -> Forecast:
        self.reads += 1
        if self.broken:
            raise RuntimeError("down")
        base = await super().forecast(place)
        hours = tuple(
            HourlyPoint(
                at(MONDAY, h),
                25.0,
                self.rain if h == self.hour else 0,
                base.hours[0].condition,
                True,
                self.uv if h == self.hour else 0,
            )
            for h in range(16, 23)
        )
        return replace(base, hours=hours)


async def home() -> Place:
    return GOIANIA


def run_weather(rig: Rig, weather: Weather, holidays: HolidayCalendar | None = None) -> RunWeather:
    plans = InMemoryPlans({"corrida": RUN})
    return RunWeather(RUN_ALERT, plans, weather, home, holidays or calendar_for(rig))


async def test_run_weather_warns_from_an_hour_before_the_alert() -> None:
    rig = Rig(at(MONDAY, 16, 54))
    weather = Weather(rain=70, uv=9)
    trigger = run_weather(rig, weather)
    await rig.tick(trigger)
    assert (rig.said, weather.reads) == ([], 0)
    rig.now += MINUTE
    await rig.tick(trigger)
    (reminder,) = rig.said
    assert reminder.id == "auto-tempo-2026-12-07"
    assert reminder.text == "Na hora da corrida a chance de chuva é de 70 por cento."
    assert reminder.expires_at == at(MONDAY, 18)
    rig.store.items.clear()
    rig.now += MINUTE
    await rig.tick(trigger)
    assert (rig.said, weather.reads) == ([], 1)


@pytest.mark.parametrize(
    ("weather", "text"),
    [
        (Weather(rain=50), "Na hora da corrida a chance de chuva é de 50 por cento."),
        (Weather(uv=8.4, hour=19), "Na hora da corrida o sol está forte, índice UV 8."),
        (Weather(rain=49, uv=7.9), None),
        (Weather(rain=90, hour=20), None),
    ],
)
async def test_run_weather_thresholds(weather: Weather, text: str | None) -> None:
    rig = Rig(at(MONDAY, 17))
    trigger = run_weather(rig, weather)
    await rig.tick(trigger)
    rig.now += MINUTE
    await rig.tick(trigger)
    assert [r.text for r in rig.said] == ([text] if text else [])
    assert weather.reads == 1


async def test_run_weather_is_silent_off_plan_on_holidays_and_when_muted() -> None:
    for now in (at(TUESDAY, 17), at(MONDAY, 18)):  # no run that day; run already started
        rig = Rig(now)
        await rig.tick(run_weather(rig, Weather(rain=90)))
        assert rig.said == []
    rig = Rig(at(MONDAY, 17))
    holidays = calendar_for(rig)
    await holidays.teach(MONDAY, "Padroeira", yearly=False)
    await rig.tick(run_weather(rig, Weather(rain=90), holidays))
    assert rig.said == []
    rig = Rig(at(MONDAY, 17))
    await rig.desk.mute("tempo", 30)
    await rig.tick(run_weather(rig, Weather(rain=90)))
    assert rig.said == []


async def test_run_weather_source_down_is_retried_after_five_minutes() -> None:
    rig = Rig(at(MONDAY, 17))
    weather = Weather(rain=70)
    weather.broken = True
    trigger = run_weather(rig, weather)
    await rig.tick(trigger)
    rig.now += MINUTE
    await rig.tick(trigger)
    assert (rig.said, weather.reads) == ([], 1)
    weather.broken = False
    rig.now += 4 * MINUTE
    await rig.tick(trigger)
    assert len(rig.said) == 1


# --- bill due


class Bills(InMemoryExpenses):
    reads = 0
    broken = False

    def __init__(self, *names: str, due: date = TUESDAY) -> None:
        super().__init__()
        for i, name in enumerate(names):
            self.add_bill(Bill(f"b{i}", name, 1000, due))

    async def bills(self, year: int, month: int) -> tuple[Bill, ...]:
        self.reads += 1
        if self.broken:
            raise RuntimeError("down")
        return await super().bills(year, month)


@pytest.mark.parametrize(
    ("names", "text"),
    [
        (("Luz",), "Vence hoje e ainda não foi paga: Luz."),
        (("Luz", "Água"), "Vencem hoje e ainda não foram pagas: Luz e Água."),
        (
            ("Luz", "Água", "Internet", "Gás"),
            "Vencem hoje e ainda não foram pagas: Luz, Água, Internet e mais uma.",
        ),
    ],
)
async def test_bill_due_names_what_is_unpaid(names: tuple[str, ...], text: str) -> None:
    rig = Rig(at(TUESDAY, 18))
    await rig.tick(BillDue(Bills(*names)))
    assert [(r.id, r.text) for r in rig.said] == [("auto-conta-2026-12-08", text)]


async def test_bill_due_waits_for_18h_reads_once_and_speaks_once() -> None:
    rig = Rig(at(TUESDAY, 17, 59))
    bills = Bills("Luz")
    trigger = BillDue(bills)
    await rig.tick(trigger)
    assert (rig.said, bills.reads) == ([], 0)
    rig.now += MINUTE
    await rig.tick(trigger)
    rig.store.items.clear()
    rig.now += MINUTE
    await rig.tick(trigger)
    assert (rig.said, bills.reads) == ([], 1)


async def test_bill_due_is_silent_when_nothing_is_due_down_late_or_muted() -> None:
    down = Bills("Luz")
    down.broken = True
    for now, bills in (
        (at(TUESDAY, 18), Bills("Luz", due=MONDAY)),
        (at(TUESDAY, 18), down),
        (at(TUESDAY, 21), Bills("Luz")),
    ):
        rig = Rig(now)
        await rig.tick(BillDue(bills))
        assert rig.said == []
    rig = Rig(at(TUESDAY, 18))
    await rig.desk.mute("conta", 30)
    await rig.tick(BillDue(Bills("Luz")))
    assert rig.said == []


async def test_bill_due_retries_a_failed_put_without_reading_again() -> None:
    rig = Rig(at(TUESDAY, 18))
    bills = Bills("Luz")
    trigger = BillDue(bills)
    rig.store.fail = True
    await rig.tick(trigger)
    rig.store.fail = False
    rig.now += MINUTE
    await rig.tick(trigger)
    assert (len(rig.said), bills.reads) == (1, 1)


# --- holiday eve


async def eve(
    rig: Rig,
    *,
    holiday: date | None = TUESDAY,
    when: datetime | None = None,
    repeat: Repeat = Repeat.WEEKDAYS,
) -> tuple[HolidayEve, HolidayCalendar]:
    holidays = calendar_for(rig)
    if holiday:
        await holidays.teach(holiday, "Padroeira", yearly=False)
    actions = InMemoryActions()
    await actions.put(
        ScheduledAction("a1", "set_light", {}, when or at(TUESDAY, 6), "acender", repeat)
    )
    trigger = HolidayEve(holidays, actions, rig.questions)
    rig.questions.register("feriado", trigger.answer)
    return trigger, holidays


async def test_holiday_eve_asks_from_20h_once() -> None:
    rig = Rig(at(MONDAY, 19, 59))
    trigger, holidays = await eve(rig)
    await rig.tick(trigger)
    assert rig.said == []
    rig.now += MINUTE
    await rig.tick(trigger)
    (reminder,) = rig.said
    assert reminder.id == "auto-feriado-2026-12-08"
    assert reminder.text == "Amanhã é feriado, Padroeira. Pulo as ações de dias úteis?"
    assert reminder.ask
    await rig.questions.delivered(reminder.id)
    assert await rig.questions.pending() == Question(reminder.id, reminder.text, ("sim", "nao"))
    rig.store.items.clear()
    rig.now += MINUTE
    await rig.tick(trigger)
    assert rig.said == []
    assert "não rodam" in await rig.questions.answer("sim")
    assert await holidays.skipped(TUESDAY)


async def test_holiday_eve_counts_an_action_still_to_run_today() -> None:
    rig = Rig(at(MONDAY, 20))
    trigger, _ = await eve(rig, when=at(MONDAY, 22))
    await rig.tick(trigger)
    assert len(rig.said) == 1


@pytest.mark.parametrize(
    ("now", "holiday", "repeat", "action_at"),
    [
        (at(MONDAY, 20), None, Repeat.WEEKDAYS, at(TUESDAY, 6)),
        (at(MONDAY, 20), TUESDAY, Repeat.DAILY, at(TUESDAY, 6)),
        (at(MONDAY, 20), TUESDAY, Repeat.WEEKDAYS, at(TUESDAY + timedelta(days=1), 6)),
        (at(MONDAY, 21, 30), TUESDAY, Repeat.WEEKDAYS, at(TUESDAY, 6)),
        (at(date(2026, 12, 11), 20), date(2026, 12, 12), Repeat.WEEKDAYS, at(MONDAY, 6)),
    ],
)
async def test_holiday_eve_stays_silent(
    now: datetime, holiday: date | None, repeat: Repeat, action_at: datetime
) -> None:
    rig = Rig(now)
    trigger, _ = await eve(rig, holiday=holiday, repeat=repeat, when=action_at)
    await rig.tick(trigger)
    assert rig.said == []


async def test_holiday_eve_muted_skipped_or_with_the_source_down() -> None:
    rig = Rig(at(MONDAY, 20))
    trigger, _ = await eve(rig)
    await rig.desk.mute("feriado", 30)
    await rig.tick(trigger)
    assert rig.said == []
    rig = Rig(at(MONDAY, 20))
    trigger, holidays = await eve(rig)
    await holidays.skip(TUESDAY)
    await rig.tick(trigger)
    assert rig.said == []
    assert "já está" in await trigger.answer({"day": "2026-12-08"}, "nao")

    class Down(InMemoryActions):
        async def all(self) -> tuple[ScheduledAction, ...]:
            raise RuntimeError("down")

    rig = Rig(at(MONDAY, 20))
    holidays = calendar_for(rig)
    await holidays.teach(TUESDAY, "Padroeira", yearly=False)
    await rig.tick(HolidayEve(holidays, Down(), rig.questions))
    assert rig.said == []


async def test_holiday_eve_no_keeps_the_actions() -> None:
    rig = Rig(at(MONDAY, 20))
    trigger, holidays = await eve(rig)
    assert "normalmente" in await trigger.answer({"day": "2026-12-08"}, "nao")
    assert not await holidays.skipped(TUESDAY)


# --- leaving and arriving


class Runner(ToolRunner):
    def __init__(self) -> None:
        self.calls: list[ToolCall] = []

    async def run(
        self, call: ToolCall, conversation_id: str, segment: str | None, *, panel: bool = False
    ) -> ToolResult:
        self.calls.append(call)
        return ToolResult(call.id, "ok")


class Home:
    def __init__(
        self, *, climate: InMemoryClimate | None = None, phone: RecordingPush | None = None
    ) -> None:
        self.now = at(TUESDAY, 12)
        self.scenes = InMemoryScenes()
        self.runner = Runner()
        self.log = RecordingLogger()
        self.phone = phone
        self.actions = PresenceActions(
            lambda: self.now,
            self.log,
            scenes=self.scenes,
            runner=self.runner,
            climate=climate,
            phone=phone,
        )

    async def with_scene(self) -> Home:
        await self.scenes.put(Scene("Chegada", (SceneStep("set_light", {"on": True}),)))
        return self


async def test_leaving_with_the_air_on_tells_the_phone_and_turns_nothing_off() -> None:
    climate = InMemoryClimate(("quarto", "sala"))
    await climate.apply("quarto", ClimateChange(power=True))
    home_ = Home(climate=climate, phone=RecordingPush())
    await home_.actions.presence_changed(False)
    assert home_.phone is not None
    assert home_.phone.sent == [("Byte", "Você saiu e o ar ficou ligado: quarto.", "default")]
    assert (await climate.get_state("quarto")).power
    assert home_.runner.calls == []


async def test_leaving_with_everything_off_says_nothing() -> None:
    home_ = Home(climate=InMemoryClimate(), phone=RecordingPush())
    await home_.actions.presence_changed(False)
    assert home_.phone is not None
    assert home_.phone.sent == []


async def test_one_unreachable_air_does_not_hide_the_other() -> None:
    class Flaky(InMemoryClimate):
        async def get_state(self, device: str) -> ClimateState:
            if device == "sala":
                raise RuntimeError("offline")
            return await super().get_state(device)

    climate = Flaky(("sala", "quarto"))
    await InMemoryClimate.apply(climate, "quarto", ClimateChange(power=True))
    home_ = Home(climate=climate, phone=RecordingPush(ok=False))
    await home_.actions.presence_changed(False)
    assert home_.phone is not None
    assert len(home_.phone.sent) == 1
    assert home_.log.names() == ["presence.climate_failed", "presence.push_failed"]


async def test_no_phone_means_no_climate_read() -> None:
    class Never(InMemoryClimate):
        async def devices(self) -> tuple[str, ...]:
            raise AssertionError("read")

    await Home(climate=Never()).actions.presence_changed(False)


@pytest.mark.parametrize(("minutes", "runs"), [(9, 0), (10, 1), (None, 1)])
async def test_arriving_runs_the_scene_only_after_ten_minutes_out(
    minutes: int | None, runs: int
) -> None:
    home_ = await Home().with_scene()
    if minutes is not None:
        await home_.actions.presence_changed(False)
        home_.now += minutes * MINUTE
    await home_.actions.presence_changed(True)
    assert [c.arguments for c in home_.runner.calls] == ['{"name": "Chegada"}'] * runs


async def test_arriving_without_the_scene_does_nothing() -> None:
    home_ = Home()
    await home_.actions.presence_changed(True)
    assert home_.runner.calls == []


async def test_a_hanging_device_list_is_given_up_before_the_callback_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Hanging(InMemoryClimate):
        async def devices(self) -> tuple[str, ...]:
            await asyncio.sleep(1)
            return ()

    monkeypatch.setattr("app.application.triggers.LIST_TIMEOUT", 0.01)
    home_ = Home(climate=Hanging(), phone=RecordingPush())
    with pytest.raises(TimeoutError):
        await home_.actions.presence_changed(False)


async def test_a_muted_study_block_reads_nothing() -> None:
    rig = Rig(at(TUESDAY, 20, 5))
    routine = CountingRoutine([task()])
    await rig.desk.mute("estudo", 30)
    await rig.tick(block_done(rig, routine))
    assert (rig.said, routine.reads) == ([], 0)


# --- one question at a time


class Asking(Trigger):
    def __init__(self, rig: Rig, kind: str) -> None:
        self.kind = kind
        self.rig = rig
        rig.questions.register(kind, self.answer)

    async def check(self, now: datetime) -> Reminder | None:
        rid = f"auto-{self.kind}-x"
        return Reminder(rid, f"{self.kind}?", now, ReminderKind.REMINDER, ask=True)

    async def ask(self, reminder: Reminder) -> None:
        await self.rig.questions.ask(self.kind, Question(reminder.id, reminder.text, ("sim",)), {})

    async def answer(self, data: Mapping[str, object], option: str) -> str:
        return "certo"


class SlowStore(Store):
    """Yields while storing, as a file does: the other trigger runs in between."""

    async def put(self, reminder: Reminder) -> None:
        await asyncio.sleep(0)
        await super().put(reminder)


async def hear(rig: Rig) -> None:
    """The speaker says what is stored and acks it."""
    for reminder in rig.said:
        await rig.questions.delivered(reminder.id)
    rig.store.items.clear()


async def test_two_questions_due_at_once_go_out_one_after_the_other() -> None:
    rig = Rig(at(TUESDAY, 20))
    rig.store = SlowStore()
    both = (Asking(rig, "estudo"), Asking(rig, "feriado"), Fixed("conta", bill_reminder()))
    await rig.tick(*both)
    assert sorted(r.id for r in rig.said) == ["auto-conta-x", "auto-estudo-x"]
    assert not await rig.desk.fired("auto-feriado-x")
    await rig.tick(*both)  # still waiting to be heard
    assert len(rig.said) == 2
    await hear(rig)
    await rig.tick(*both)  # heard, not answered
    assert rig.said == []
    assert await rig.questions.answer("sim") == "certo"
    await rig.tick(*both)
    assert [r.id for r in rig.said] == ["auto-feriado-x"]


async def test_a_second_question_waits_out_the_fifteen_minutes_of_the_first() -> None:
    rig = Rig(at(TUESDAY, 20))
    await rig.tick(Asking(rig, "feriado"))
    await hear(rig)
    second = Asking(rig, "estudo")
    rig.now += 14 * MINUTE
    await rig.tick(second)
    assert rig.said == []
    rig.now += MINUTE
    await rig.tick(second)
    assert [r.id for r in rig.said] == ["auto-estudo-x"]


async def test_no_question_goes_out_while_the_questions_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = Rig(at(TUESDAY, 20))
    read = rig.state.read

    async def broken(key: str) -> dict[str, object]:
        if key == "questions":
            raise OSError("disk")
        return await read(key)

    monkeypatch.setattr(rig.state, "read", broken)
    await rig.tick(Asking(rig, "estudo"), Asking(rig, "feriado"), Fixed("conta", bill_reminder()))
    assert [r.id for r in rig.said] == ["auto-conta-x"]
