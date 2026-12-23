from __future__ import annotations

import asyncio
import contextlib
from datetime import date, time, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_state import InMemoryState
from app.application.habits import HabitLog, run_habits
from app.application.tools.actions import ScheduleAction
from app.application.tools.lights import SetLight
from app.application.triggers import HabitOffer
from app.domain.actions import Repeat, ScheduledAction
from app.domain.exceptions import StateError
from app.domain.habits import Entry, Habit, find_habit
from tests.fakes.logger import RecordingLogger
from tests.unit.application.test_proactive import TUESDAY, Rig, at

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

NOW = at(TUESDAY, 19)


def on_day(ago: int, hour: int, minute: int = 0) -> datetime:
    """That clock time, `ago` days before TUESDAY."""
    return at(TUESDAY - timedelta(days=ago), hour, minute)


def light(ago: int, hour: int, minute: int = 0, *, on: bool = True, name: str = "") -> Entry:
    return Entry("set_light", name, on, on_day(ago, hour, minute))


def nightly(*minutes: int, on: bool = True, name: str = "") -> list[Entry]:
    return [light(i + 1, 22, m, on=on, name=name) for i, m in enumerate(minutes)]


# --- domain


def test_three_days_are_not_a_habit_and_four_are_at_the_median() -> None:
    assert find_habit(nightly(30, 30, 30), NOW) is None
    habit = find_habit(nightly(20, 31, 33, 38), NOW)
    assert habit is not None
    assert (habit.action, habit.on, habit.at, habit.days) == ("set_light", True, time(22, 30), 4)


def test_repeats_in_one_day_count_once() -> None:
    assert find_habit([light(1, 22, m) for m in (0, 5, 10, 15)], NOW) is None


def test_old_or_scattered_entries_are_not_a_habit() -> None:
    assert find_habit([light(i, 22) for i in (8, 9, 10, 11)], NOW) is None
    assert find_habit([light(i, 10 + i) for i in range(1, 6)], NOW) is None


def test_times_compare_around_midnight() -> None:
    # 00:10 belongs to the notice day before: four distinct days
    entries = [light(4, 23, 50), light(2, 0, 10), light(2, 23, 55), light(0, 0, 5)]
    habit = find_habit(entries, NOW)
    assert habit is not None
    assert (habit.at, habit.days) == (time(0, 0), 4)


# --- the log


class Kit:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now
        self.state = InMemoryState()
        self.log = RecordingLogger()
        self.habits = HabitLog(self.state, self.clock, self.log)

    def clock(self) -> datetime:
        return self.now


async def keys(habits: HabitLog) -> list[tuple[str, str, bool]]:
    return [(e.action, e.device, e.on) for e in await habits.entries()]


@pytest.mark.parametrize(
    ("tool", "args", "noted"),
    [
        ("set_light", {"name": "Sala", "power": True}, ("set_light", "Sala", True)),
        ("set_climate", {"power": False}, ("set_climate", "", False)),
        ("set_light", {"brightness": 40}, None),
        ("set_light", {"power": None, "hue": 3}, None),
        ("play_music", {"uri": "secret"}, ("music", "", True)),
        ("control_music", {"paused": True}, ("music", "", False)),
        ("control_music", {"paused": False}, ("music", "", True)),
        ("control_music", {"volume": 3}, None),
        ("run_scene", {"name": "x"}, None),
    ],
)
async def test_what_is_noted(
    tool: str, args: Mapping[str, object], noted: tuple[str, str, bool] | None
) -> None:
    kit = Kit()
    kit.habits.note(tool, args, "c1")
    assert await keys(kit.habits) == ([] if noted is None else [noted])


@pytest.mark.parametrize("cid", ["scheduler", "block-alerts", "presence"])
async def test_what_byte_runs_by_itself_is_not_noted(cid: str) -> None:
    kit = Kit()
    kit.habits.note("set_light", {"power": True}, cid)
    assert await keys(kit.habits) == []


async def test_notes_made_before_the_first_load_survive_a_restart() -> None:
    kit = Kit()
    kit.habits.note("set_light", {"power": True}, "c1")
    await kit.habits.flush()
    again = HabitLog(kit.state, kit.clock, kit.log)
    again.note("set_light", {"power": False}, "c1")
    await again.flush()
    assert [on for _, _, on in await keys(HabitLog(kit.state, kit.clock, kit.log))] == [True, False]


async def test_only_the_action_the_device_and_the_time_are_stored() -> None:
    kit = Kit()
    kit.habits.note("play_music", {"uri": "segredo", "device": "quarto"}, "c1")
    await kit.habits.flush()
    assert await kit.state.read("habits") == {"entries": [["music", "", True, NOW.isoformat()]]}
    assert "segredo" not in str(kit.log.events)


async def test_the_log_holds_14_days_and_500_entries() -> None:
    kit = Kit()
    kit.habits.note("set_light", {"power": True}, "c1")
    await kit.habits.flush()
    kit.now += timedelta(days=14, minutes=1)
    await kit.habits.flush()  # prunes with nothing new
    assert (await kit.state.read("habits"))["entries"] == []
    for _ in range(600):
        kit.habits.note("set_light", {"power": True}, "c1")
    await kit.habits.flush()
    assert len(await kit.habits.entries()) == 500


class Broken(InMemoryState):
    def __init__(self) -> None:
        super().__init__()
        self.fail = False

    async def read(self, key: str) -> dict[str, object]:
        if self.fail:
            raise StateError("down")
        return await super().read(key)


async def test_a_failed_read_never_overwrites_and_the_notes_wait() -> None:
    kit = Kit()
    state = Broken()
    habits = HabitLog(state, kit.clock, kit.log)
    habits.note("set_light", {"power": True}, "c1")
    await habits.flush()
    state.fail = True
    habits.note("set_light", {"power": False}, "c1")
    await habits.flush()
    state.fail = False
    assert len((await state.read("habits"))["entries"]) == 1  # type: ignore[arg-type]
    await habits.flush()
    assert len((await state.read("habits"))["entries"]) == 2  # type: ignore[arg-type]


async def test_the_loop_writes_when_it_is_stopped() -> None:
    kit = Kit()

    async def stop(_: float) -> None:
        kit.habits.note("set_light", {"power": True}, "c1")
        raise asyncio.CancelledError

    with contextlib.suppress(asyncio.CancelledError):
        await run_habits(kit.habits, sleep=stop)
    assert (await kit.state.read("habits"))["entries"]


# --- the offer


class Home:
    def __init__(
        self,
        rig: Rig,
        entries: list[Entry],
        *,
        lamps: tuple[str, ...] = ("lampada",),
        actions: InMemoryActions | None = None,
        airs: tuple[str, ...] = ("ar",),
    ) -> None:
        self.rig = rig
        self.habits = HabitLog(rig.state, rig.clock, rig.log)
        self.entries = entries
        self.actions = actions or InMemoryActions()
        light_port = InMemoryLight(lamps)
        tool = SetLight(light_port)
        self.schedule = ScheduleAction(self.actions, lambda _: tool, rig.clock)
        self.climate = InMemoryClimate(airs)
        self.offer = HabitOffer(
            self.habits,
            self.actions,
            self.schedule,
            rig.questions,
            devices={"set_light": light_port.devices, "set_climate": self.climate.devices},
            clock=rig.clock,
            log=rig.log,
        )
        rig.questions.register(self.offer.kind, self.offer.answer)

    async def seed(self) -> None:
        rows = [[e.action, e.device, e.on, e.at.isoformat()] for e in self.entries]
        await self.rig.state.write("habits", {"entries": rows})

    async def offered(self) -> str | None:
        """One pass of the loop; the question is delivered as the voice would."""
        self.rig.store.items.clear()
        await self.rig.tick(self.offer)
        if not self.rig.said:
            return None
        (reminder,) = self.rig.said
        await self.rig.questions.delivered(reminder.id)
        return reminder.text


async def home_with(entries: list[Entry], **kwargs: object) -> Home:
    home = Home(Rig(NOW), entries, **kwargs)  # type: ignore[arg-type]
    await home.seed()
    return home


OFFER = "Notei que você costuma ligar a luz às 22 e 30. Quer que eu faça isso sozinho?"


async def test_offers_at_19h_and_sim_schedules_it_daily() -> None:
    # one lamp: however it was called, it is the same habit
    names = ["", "a luz", "luz do quarto", "lampada"]
    home = await home_with([light(i + 1, 22, 30, name=n) for i, n in enumerate(names)])
    home.rig.now = NOW - timedelta(minutes=1)
    assert await home.offered() is None
    home.rig.now = NOW
    assert await home.offered() == OFFER
    (reminder,) = home.rig.said
    assert reminder.id == "auto-habit-2026-12-08"
    reply = await home.rig.questions.answer("sim")
    assert reply == "Certo, vou ligar a luz todo dia às 22 e 30."
    (action,) = await home.actions.all()
    assert (action.tool, dict(action.args), action.repeat) == (
        "set_light",
        {"power": True},
        Repeat.DAILY,
    )
    assert (action.at, action.label) == (at(TUESDAY, 22, 30), "ligar a luz")


async def test_with_two_lamps_the_offer_names_the_configured_one() -> None:
    home = await home_with(nightly(0, 0, 0, 0, name="Sala"), lamps=("sala", "quarto"))
    text = await home.offered()
    assert text is not None
    assert "ligar a luz sala às 22 horas" in text
    await home.rig.questions.answer("sim")
    (action,) = await home.actions.all()
    assert dict(action.args) == {"name": "sala", "power": True}


async def test_an_hour_already_past_is_scheduled_for_tomorrow() -> None:
    home = await home_with([light(i + 1, 7, 0) for i in range(4)])
    await home.offered()
    await home.rig.questions.answer("sim")
    (action,) = await home.actions.all()
    assert action.at == at(TUESDAY + timedelta(days=1), 7)


@pytest.mark.parametrize(
    ("when", "args", "offered"),
    [
        (time(22, 0), {"power": True}, False),
        (time(23, 0), {"name": "a luz", "hue": 3}, False),  # a look turns it on
        (time(21, 55), {"power": True}, True),
        (time(22, 30), {"power": False}, True),
    ],
)
async def test_an_existing_schedule_near_it_suppresses_the_offer(
    when: time, args: dict[str, object], offered: bool
) -> None:
    actions = InMemoryActions()
    next_run = at(TUESDAY + timedelta(days=1), when.hour, when.minute)
    await actions.put(ScheduledAction("a", "set_light", args, next_run, "x", Repeat.DAILY))
    home = await home_with(nightly(30, 30, 30, 30), actions=actions)
    assert (await home.offered() is not None) is offered


async def test_nao_silences_that_habit_for_30_days_even_if_the_median_moves() -> None:
    home = await home_with(nightly(30, 30, 30, 30))
    assert await home.offered() == OFFER
    assert "um mês" in await home.rig.questions.answer("nao")
    assert await home.actions.all() == ()
    for days, expected in ((1, False), (29, False), (30, True)):
        home.rig.now = NOW + timedelta(days=days)
        home.entries = [
            Entry("set_light", "", True, home.rig.now - timedelta(days=i, hours=-3, minutes=-35))
            for i in (1, 2, 3, 4)
        ]
        rows = [[e.action, e.device, e.on, e.at.isoformat()] for e in home.entries]
        data = await home.rig.state.read("habits")
        await home.rig.state.write("habits", {**data, "entries": rows})
        assert (await home.offered() is not None) is expected


async def test_a_refused_top_habit_lets_the_next_one_through() -> None:
    top = nightly(30, 30, 30, 30, 30)
    home = await home_with(top + [light(i, 7) for i in (1, 2, 3, 4)])
    assert await home.offered() == OFFER
    await home.rig.questions.answer("nao")
    home.rig.now = NOW + timedelta(days=1)
    text = await home.offered()
    assert text is not None
    assert "às 7 horas" in text


async def test_a_habit_the_scheduler_would_refuse_is_not_offered() -> None:
    home = await home_with(nightly(30, 30, 30, 30))

    def refuse(name: str, inner: Mapping[str, object]) -> None:
        raise StateError(name)

    home.schedule.check = refuse  # type: ignore[method-assign]
    assert await home.offered() is None


async def test_a_failed_creation_is_said_and_nothing_is_kept() -> None:
    class Full(InMemoryActions):
        async def put(self, action: ScheduledAction) -> None:
            raise OSError("disk")

    home = await home_with(nightly(30, 30, 30, 30), actions=Full())
    await home.offered()
    asked = (await home.rig.state.read("habits"))["refused"]
    assert await home.rig.questions.answer("sim") == "Não consegui agendar isso."
    assert (await home.rig.state.read("habits"))["refused"] == asked


async def test_the_day_is_the_reminder_id() -> None:
    home = await home_with(nightly(30, 30, 30, 30))
    await home.offered()
    assert home.rig.said[0].id == f"auto-habit-{date(2026, 12, 8)}"


@pytest.mark.parametrize(
    ("action", "device", "on", "said"),
    [
        ("set_light", "luz da sala", True, "ligar a luz da sala"),
        ("set_light", "abajur", False, "apagar a luz abajur"),
        ("set_climate", "ar do quarto", True, "ligar o ar do quarto"),
        ("set_climate", "ar-condicionado sala", False, "desligar o ar-condicionado sala"),
        ("music", "", True, "tocar música"),
        ("music", "", False, "pausar a música"),
    ],
)
async def test_the_sentence_names_the_action_once(
    action: str, device: str, on: bool, said: str
) -> None:
    entries = [Entry(action, device, on, on_day(i, 22)) for i in (1, 2, 3, 4)]
    home = await home_with(
        entries,
        lamps=("luz da sala", "abajur"),
        airs=("ar do quarto", "ar-condicionado sala"),
    )
    assert await home.offered() == (
        f"Notei que você costuma {said} às 22 horas. Quer que eu faça isso sozinho?"
    )


async def test_a_tool_whose_devices_cannot_be_listed_waits_for_another_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    air = [Entry("set_climate", "ar", True, on_day(i, 22)) for i in range(1, 6)]
    home = await home_with(air + [light(i, 7) for i in (1, 2, 3, 4)])

    async def down() -> tuple[str, ...]:
        raise StateError("down")

    monkeypatch.setitem(home.offer._devices, "set_climate", down)  # pyright: ignore
    text = await home.offered()
    assert text is not None
    assert "ligar a luz às 7 horas" in text


async def test_expired_refusals_are_dropped_on_the_next_write() -> None:
    kit = Kit()
    await kit.habits.refuse(Habit("set_light", "", True, time(22, 30), 4))
    kit.now += timedelta(days=29)
    await kit.habits.flush()
    assert (await kit.state.read("habits"))["refused"]
    kit.now += timedelta(days=1)
    await kit.habits.flush()
    assert (await kit.state.read("habits"))["refused"] == []


async def test_an_unanswered_offer_is_not_repeated_for_a_week() -> None:
    home = await home_with(nightly(30, 30, 30, 30))
    assert await home.offered() == OFFER
    habit = Habit("set_light", "", True, time(22, 30), 4)
    home.rig.now = NOW + timedelta(days=6, hours=23)
    assert await home.habits.refused(habit)
    home.rig.now = NOW + timedelta(days=7)
    assert not await home.habits.refused(habit)


async def test_a_nao_still_means_a_month() -> None:
    home = await home_with(nightly(30, 30, 30, 30))
    assert await home.offered() == OFFER
    await home.rig.questions.answer("nao")
    habit = Habit("set_light", "", True, time(22, 30), 4)
    home.rig.now = NOW + timedelta(days=29)
    assert await home.habits.refused(habit)
