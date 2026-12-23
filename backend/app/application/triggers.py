"""The reasons Byte has to speak first, and what it does when the owner leaves or arrives."""

from __future__ import annotations

import asyncio
import json
import re
from abc import abstractmethod
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from app.application.proactive import Trigger
from app.application.questions import Question
from app.application.tools.args import plain, same
from app.domain.actions import Repeat
from app.domain.briefing import RAIN_WARNING, cap
from app.domain.climate import ClimateState
from app.domain.exceptions import DomainError, ToolArgumentError
from app.domain.habits import Entry, Habit, apart, find_habits, reduce_call
from app.domain.plans import run_session
from app.domain.reminders import AUTO_PREFIX, Reminder, ReminderKind, spoken_time
from app.domain.tools import ToolCall
from app.domain.weather import fold

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from app.application.habits import HabitLog
    from app.application.holiday_calendar import HolidayCalendar
    from app.application.questions import Questions
    from app.application.tool_runner import ToolRunner
    from app.application.tools.actions import ScheduleAction
    from app.domain.plans import BlockAlert
    from app.domain.routine import RoutineTask
    from app.domain.weather import Place
    from app.ports.actions import ActionStorePort
    from app.ports.climate import ClimatePort
    from app.ports.expenses import ExpensesPort
    from app.ports.logger import LoggerPort
    from app.ports.plans import PlansPort
    from app.ports.push import PushPort
    from app.ports.routine_source import RoutineSourcePort
    from app.ports.routine_writer import RoutineWriterPort
    from app.ports.scenes import ScenesPort
    from app.ports.weather import WeatherPort

EXPIRES = timedelta(hours=2)
RETRY_AFTER = timedelta(minutes=5)  # a source is not asked again sooner than this
ASK_FROM = timedelta(minutes=5)
ASK_UNTIL = timedelta(minutes=30)
PENDING = ("", "Planejada")
STUDY = re.compile(r"\b(estud\w*|go)\b")
STARTS = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
RUN_AFTER_ALERT = timedelta(minutes=5)  # the block alert says "em 5 minutos"
RUN_LOOK_BEFORE = timedelta(hours=1)
UV_WARNING = 8
BILLS_FROM, BILLS_UNTIL = time(18), time(21)
BILLS_NAMED = 3
EVE_FROM, EVE_UNTIL = time(20), time(21, 30)
FRIDAY = 4
HABIT_FROM, HABIT_UNTIL = time(19), time(20)  # before the holiday question replaces it
HABIT_NEAR = 30  # minutes from a schedule that already does it
UNANSWERED_FOR = timedelta(days=7)
DEVICES_TIMEOUT = 3.0
HABIT_WORDS = {
    ("set_light", True): "ligar a luz",
    ("set_light", False): "apagar a luz",
    ("set_climate", True): "ligar o ar",
    ("set_climate", False): "desligar o ar",
    ("music", True): "tocar música",
    ("music", False): "pausar a música",
}
NAMES_ITSELF = frozenset({"luz", "lampada", "ar"})
SCENE = "chegada"
SCENE_USER = "presence"
OUT_AT_LEAST = timedelta(minutes=10)  # a geofence flaps
# together they leave room for the message inside the presence callback's 10 s
LIST_TIMEOUT, CLIMATE_TIMEOUT = 3.0, 4.0


def _auto(
    kind: str, occasion: str, text: str, now: datetime, expires: datetime, *, ask: bool = False
) -> Reminder:
    rid = f"{AUTO_PREFIX}{kind}-{occasion}"
    return Reminder(rid, cap(text), now, ReminderKind.REMINDER, expires, ask=ask)


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} e {names[-1]}"


def _ended(task: RoutineTask, now: datetime) -> datetime | None:
    """When a study block with a time and a duration ends; None for any other task."""
    start = STARTS.fullmatch(task.start.strip())
    if start is None or task.minutes is None:
        return None
    if not STUDY.search(fold(f"{task.kind} {task.title}")):
        return None
    begins = datetime.combine(task.day, time(int(start[1]), int(start[2])), now.tzinfo)
    return begins + timedelta(minutes=task.minutes)


class BlockDone(Trigger):
    """Asks whether the study block that just ended was done."""

    kind = "estudo"

    def __init__(
        self,
        source: RoutineSourcePort,
        writer: RoutineWriterPort,
        questions: Questions,
        holidays: HolidayCalendar,
    ) -> None:
        self._source = source
        self._writer = writer
        self._questions = questions
        self._holidays = holidays
        self._tasks: tuple[RoutineTask, ...] = ()
        self._read_at: datetime | None = None
        self._asking: dict[str, object] = {}

    async def check(self, now: datetime) -> Reminder | None:
        ended = [
            (end, task)
            for task in await self._recent(now)
            if task.status in PENDING
            and (end := _ended(task, now)) is not None
            and ASK_FROM <= now - end <= ASK_UNTIL
        ]
        if not ended:
            return None
        task = max(ended, key=lambda pair: pair[0])[1]
        if await self._holidays.on(task.day):
            return None
        self._asking = {"task": task.id, "day": task.day.isoformat()}
        text = f"Terminou: {task.title.rstrip(' .?!')}?"
        occasion = f"{task.day.isoformat()}-{task.id}"
        return _auto(self.kind, occasion, text, now, now + EXPIRES, ask=True)

    async def _recent(self, now: datetime) -> tuple[RoutineTask, ...]:
        if self._read_at is None or now - self._read_at >= RETRY_AFTER:
            # marked first: a source that is down is not asked every minute
            self._read_at, self._tasks = now, ()
            today = now.date()
            self._tasks = await self._source.tasks(
                today - timedelta(days=1), today + timedelta(days=1)
            )
        return self._tasks

    async def ask(self, reminder: Reminder) -> None:
        question = Question(reminder.id, reminder.text, ("sim", "minima", "nao"))
        await self._questions.ask(self.kind, question, self._asking)

    async def answer(self, data: Mapping[str, object], option: str) -> str:
        day = date.fromisoformat(str(data["day"]))
        tasks = await self._source.tasks(day, day + timedelta(days=1))
        task = next((t for t in tasks if t.id == data["task"]), None)
        if task is None:
            return "Não achei mais essa task."
        if task.status not in PENDING:
            return f"{task.title} já está como {task.status}."
        if option == "nao":
            return "Certo, deixo como está."
        status = "Feita" if option == "sim" else "Mínima"
        await self._writer.set_status(task.id, status)
        return f"{task.title}: {status}."


class DailyReading(Trigger):
    """Inside its window the source is read once a day; a failed reading waits 5 minutes."""

    def __init__(self) -> None:
        self._day: date | None = None
        self._found: Reminder | None = None
        self._tried: datetime | None = None

    @abstractmethod
    def _open(self, now: datetime) -> bool: ...

    @abstractmethod
    async def _read(self, now: datetime) -> Reminder | None: ...

    async def check(self, now: datetime) -> Reminder | None:
        if not self._open(now):
            return None
        if self._day != now.date():
            if self._tried is not None and now - self._tried < RETRY_AFTER:
                return None
            self._tried = now
            self._found = await self._read(now)
            self._day = now.date()
        return self._found  # kept: a notice that could not be stored is offered again


class RunWeather(DailyReading):
    """Before a run: rain or a strong sun at that hour."""

    kind = "tempo"

    def __init__(
        self,
        alert: BlockAlert,
        plans: PlansPort,
        weather: WeatherPort,
        home: Callable[[], Awaitable[Place]],
        holidays: HolidayCalendar,
    ) -> None:
        super().__init__()
        self._alert = alert
        self._plans = plans
        self._weather = weather
        self._home = home
        self._holidays = holidays

    def _start(self, now: datetime) -> datetime:
        return datetime.combine(now.date(), self._alert.at, now.tzinfo) + RUN_AFTER_ALERT

    def _open(self, now: datetime) -> bool:
        start = self._start(now)
        opens = start - RUN_AFTER_ALERT - RUN_LOOK_BEFORE
        return now.weekday() in self._alert.weekdays and opens <= now < start

    async def _read(self, now: datetime) -> Reminder | None:
        day = now.date()
        if await self._holidays.on(day):
            return None
        if run_session(await self._plans.read("corrida"), day) is None:
            return None
        forecast = await self._weather.forecast(await self._home())
        start = self._start(now)
        hour = timedelta(hours=1)
        # the hour the run starts in, up to an hour after it starts
        hours = [p for p in forecast.hours if start - hour < p.time <= start + hour]
        rain = max((p.rain_chance for p in hours), default=0)
        uv = max((p.uv for p in hours), default=0.0)
        if rain >= RAIN_WARNING:
            text = f"Na hora da corrida a chance de chuva é de {rain} por cento."
        elif uv >= UV_WARNING:
            text = f"Na hora da corrida o sol está forte, índice UV {round(uv)}."
        else:
            return None
        return _auto(self.kind, day.isoformat(), text, now, start)


class BillDue(DailyReading):
    """In the evening: what is due today and still unpaid."""

    kind = "conta"

    def __init__(self, expenses: ExpensesPort) -> None:
        super().__init__()
        self._expenses = expenses

    def _open(self, now: datetime) -> bool:
        return BILLS_FROM <= now.time() < BILLS_UNTIL

    async def _read(self, now: datetime) -> Reminder | None:
        day = now.date()
        bills = await self._expenses.bills(day.year, day.month)
        names = [b.description.rstrip(" .") for b in bills if b.due == day]
        if not names:
            return None
        if len(names) > BILLS_NAMED:
            rest = len(names) - BILLS_NAMED
            names = [*names[:BILLS_NAMED], f"mais {'uma' if rest == 1 else rest}"]
        verb = "Vence hoje e ainda não foi paga"
        if len(names) > 1:
            verb = "Vencem hoje e ainda não foram pagas"
        return _auto(self.kind, day.isoformat(), f"{verb}: {_listed(names)}.", now, now + EXPIRES)


class HolidayEve(Trigger):
    """On the eve of a weekday holiday: skip the "dias úteis" actions?"""

    kind = "feriado"

    def __init__(
        self, holidays: HolidayCalendar, actions: ActionStorePort, questions: Questions
    ) -> None:
        self._holidays = holidays
        self._actions = actions
        self._questions = questions
        self._asking: dict[str, object] = {}

    async def check(self, now: datetime) -> Reminder | None:
        if not EVE_FROM <= now.time() < EVE_UNTIL:
            return None
        tomorrow = now.date() + timedelta(days=1)
        holiday = await self._holidays.on(tomorrow)
        if holiday is None or tomorrow.weekday() > FRIDAY:
            return None
        if await self._holidays.skipped(tomorrow):
            return None
        # `at` is the next run: one still to happen today is due tomorrow as well
        if not any(
            a.repeat is Repeat.WEEKDAYS and a.at.astimezone(now.tzinfo).date() <= tomorrow
            for a in await self._actions.all()
        ):
            return None
        self._asking = {"day": tomorrow.isoformat()}
        text = f"Amanhã é feriado, {holiday.name}. Pulo as ações de dias úteis?"
        return _auto(self.kind, tomorrow.isoformat(), text, now, now + EXPIRES, ask=True)

    async def ask(self, reminder: Reminder) -> None:
        question = Question(reminder.id, reminder.text, ("sim", "nao"))
        await self._questions.ask(self.kind, question, self._asking)

    async def answer(self, data: Mapping[str, object], option: str) -> str:
        day = date.fromisoformat(str(data["day"]))
        if await self._holidays.skipped(day):
            return "Esse feriado já está sem as ações de dias úteis."
        if option != "sim":
            return "Certo, elas rodam normalmente."
        await self._holidays.skip(day)
        return "Certo, no feriado as ações de dias úteis não rodam."


def _habit(data: Mapping[str, object]) -> Habit:
    at = time.fromisoformat(str(data["at"]))
    return Habit(str(data["action"]), str(data["device"]), bool(data["on"]), at, 0)


def _habit_call(habit: Habit) -> tuple[str, dict[str, object]]:
    """The scheduled action that does what the habit is."""
    if habit.action == "music":
        return ("play_music", {}) if habit.on else ("control_music", {"paused": True})
    named: dict[str, object] = {"name": habit.device} if habit.device else {}
    return habit.action, {**named, "power": habit.on}


def _habit_words(habit: Habit) -> str:
    words = HABIT_WORDS[habit.action, habit.on]
    if not habit.device:
        return words
    # "a luz da sala" already says what it is: not "a luz luz da sala"
    if NAMES_ITSELF & set(plain(habit.device).replace("-", " ").split()):
        words = words.rsplit(" ", 1)[0]
    return f"{words} {habit.device}"


class HabitOffer(DailyReading):
    """In the evening: offers to do by itself what the owner repeats."""

    kind = "habit"

    def __init__(
        self,
        habits: HabitLog,
        actions: ActionStorePort,
        schedule: ScheduleAction,
        questions: Questions,
        *,
        devices: Mapping[str, Callable[[], Awaitable[tuple[str, ...]]]],
        clock: Callable[[], datetime],
        log: LoggerPort,
    ) -> None:
        super().__init__()
        self._habits = habits
        self._actions = actions
        self._schedule = schedule
        self._questions = questions
        self._devices = devices
        self._clock = clock
        self._log = log
        self._asking: dict[str, object] = {}

    def _open(self, now: datetime) -> bool:
        return HABIT_FROM <= now.time() < HABIT_UNTIL

    async def _read(self, now: datetime) -> Reminder | None:
        names = await self._names()
        entries = [
            Entry(e.action, _device(names, e.action, e.device), e.on, e.at)
            for e in await self._habits.entries()
        ]
        for habit in find_habits(entries, now):
            # without the list, spellings split and a "não" or a schedule would be missed
            if habit.action in self._devices and habit.action not in names:
                continue
            if await self._habits.refused(habit) or await self._scheduled(habit, names, now):
                continue
            try:
                self._schedule.check(*_habit_call(habit))
            except ToolArgumentError:
                continue
            self._asking = {
                "action": habit.action,
                "device": habit.device,
                "on": habit.on,
                "at": habit.at.isoformat("minutes"),
            }
            usual = f"{_habit_words(habit)} {spoken_time(datetime.combine(now.date(), habit.at))}"
            text = f"Notei que você costuma {usual}. Quer que eu faça isso sozinho?"
            day = now.date().isoformat()
            return _auto(self.kind, day, text, now, now + EXPIRES, ask=True)
        return None

    async def ask(self, reminder: Reminder) -> None:
        question = Question(reminder.id, reminder.text, ("sim", "nao"))
        await self._questions.ask(self.kind, question, self._asking)
        # silence is an answer too: the same offer does not come back tomorrow
        await self._habits.refuse(_habit(self._asking), UNANSWERED_FOR)

    async def answer(self, data: Mapping[str, object], option: str) -> str:
        habit = _habit(data)
        at = habit.at
        if option != "sim":
            await self._habits.refuse(habit)
            return "Certo, não pergunto isso de novo por um mês."
        now = self._clock()
        first = datetime.combine(now.date(), at, now.tzinfo)
        if first <= now:
            first += timedelta(days=1)
        words = _habit_words(habit)
        tool, args = _habit_call(habit)
        try:
            if await self._scheduled(habit, await self._names(), now):
                return "Isso já está agendado."
            await self._schedule.execute(
                {
                    "tool": tool,
                    "args": json.dumps(args),
                    "at": first.isoformat(),
                    "repeat": Repeat.DAILY.value,
                    "label": words,
                },
                f"habit:{habit.action}:{habit.device}:{habit.on}:{data['at']}",
            )
        except (DomainError, OSError) as exc:
            self._log.warning("habits.schedule_failed", error=type(exc).__name__)
            return "Não consegui agendar isso."
        return f"Certo, vou {words} todo dia {spoken_time(first)}."

    async def _names(self) -> dict[str, tuple[str, ...]]:
        """The configured devices of each tool; one that does not answer in time is left out."""
        found = await asyncio.gather(
            *(asyncio.wait_for(read(), DEVICES_TIMEOUT) for read in self._devices.values()),
            return_exceptions=True,
        )
        return {
            tool: names
            for tool, names in zip(self._devices, found, strict=True)
            if isinstance(names, tuple)
        }

    async def _scheduled(
        self, habit: Habit, names: Mapping[str, tuple[str, ...]], now: datetime
    ) -> bool:
        for action in await self._actions.all():
            # a light or air action that does not say power turns it on
            said = {k: v for k, v in action.args.items() if v is not None}
            key = reduce_call(action.tool, {"power": True, **said})
            if (
                key is not None
                and (key[0], key[2]) == (habit.action, habit.on)
                and same(_device(names, key[0], key[1]), habit.device)
                and apart(action.at.astimezone(now.tzinfo).time(), habit.at) <= HABIT_NEAR
            ):
                return True
        return False


def _device(names: Mapping[str, tuple[str, ...]], tool: str, said: str) -> str:
    """With a single device every name means it; else the configured spelling."""
    known = names.get(tool, ())
    if len(known) == 1:
        return ""
    return next((name for name in known if same(name, said)), said)


class PresenceActions:
    """Leaving with the air on tells the phone; arriving runs the scene "chegada"."""

    def __init__(
        self,
        clock: Callable[[], datetime],
        log: LoggerPort,
        *,
        scenes: ScenesPort,
        runner: ToolRunner,
        climate: ClimatePort | None = None,
        phone: PushPort | None = None,
    ) -> None:
        self._clock = clock
        self._log = log
        self._scenes = scenes
        self._runner = runner
        self._climate = climate
        self._phone = phone
        self._left_at: datetime | None = None

    async def presence_changed(self, arrived: bool) -> None:
        if arrived:
            await self._arrived()
        else:
            await self._left()

    async def _left(self) -> None:
        self._left_at = self._clock()  # before any await: the return may come at once
        if self._climate is None or self._phone is None:
            return
        names = await asyncio.wait_for(self._climate.devices(), LIST_TIMEOUT)
        states = await asyncio.gather(
            *(asyncio.wait_for(self._climate.get_state(n), CLIMATE_TIMEOUT) for n in names),
            return_exceptions=True,
        )
        on: list[str] = []
        for name, state in zip(names, states, strict=True):
            if isinstance(state, ClimateState):
                if state.power:
                    on.append(name)
            else:
                self._log.warning("presence.climate_failed", error=type(state).__name__)
        if not on:
            return
        text = f"Você saiu e o ar ficou ligado: {_listed(on)}."
        if not await self._phone.send("Byte", text, "default"):
            self._log.warning("presence.push_failed")

    async def _arrived(self) -> None:
        left, self._left_at = self._left_at, None
        if left is not None and self._clock() - left < OUT_AT_LEAST:
            return
        scenes = await self._scenes.all()
        name = next((s.name for s in scenes if same(s.name, SCENE)), None)
        if name is not None:
            call = ToolCall(uuid4().hex, "run_scene", json.dumps({"name": name}))
            await self._runner.run(call, SCENE_USER, None)
