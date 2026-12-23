from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.in_memory_state import InMemoryState
from app.adapters.memory.in_memory_weather import InMemoryWeather
from app.application.briefing import Briefing, BriefingSchedule, run_briefing
from app.application.holiday_calendar import HolidayCalendar
from app.application.tools.briefing import DailyBriefing
from app.application.tools.catalog import build_tool_registry
from app.application.tools.reminders import CancelReminder, ListReminders
from app.application.weather_display import WeatherDisplay
from app.domain.exceptions import ReminderNotFoundError, WeatherUnavailableError
from app.domain.reminders import Reminder, ReminderKind
from app.domain.routine import RoutineTask
from app.ports.reminders import ReminderStorePort
from app.ports.routine_source import RoutineSourcePort
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from app.domain.weather import Forecast, Place

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 7, 30, tzinfo=UTC)
SCHEDULE = BriefingSchedule(time(7, 0), frozenset(range(7)))


class MemReminders(ReminderStorePort):
    def __init__(self) -> None:
        self.items: dict[str, Reminder] = {}

    async def all(self) -> tuple[Reminder, ...]:
        return tuple(self.items.values())

    async def put(self, reminder: Reminder) -> None:
        self.items[reminder.id] = reminder

    async def remove(self, reminder_id: str) -> None:
        if self.items.pop(reminder_id, None) is None:
            raise ReminderNotFoundError(reminder_id)


class Notion(RoutineSourcePort):
    async def notes(self) -> str:
        return ""

    async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
        return (RoutineTask(start, "19:00", 90, "Go", "Go", "Planejada", "", ""),)

    async def aclose(self) -> None:
        return None


class DownWeather(InMemoryWeather):
    async def forecast(self, place: Place) -> Forecast:
        raise WeatherUnavailableError("503")


def make(
    weather: InMemoryWeather | None = None,
    store: MemReminders | None = None,
    *,
    notion: bool = False,
    extra: Sequence[Callable[[], Awaitable[str | None]]] = (),
    timeout: float = 5.0,
) -> Briefing:
    weather = weather or InMemoryWeather()
    return Briefing(
        weather,
        WeatherDisplay(weather, "Goiânia, GO"),
        InMemoryCalendar(),
        store or MemReminders(),
        Notion() if notion else None,
        lambda: NOW,
        extra,
        owner="Ana",
        timeout=timeout,
    )


async def test_compose_greets_and_dates_even_when_everything_else_is_empty() -> None:
    text = await make(DownWeather()).compose()
    assert text == "Bom dia, Ana. Hoje é sexta-feira, 4 de dezembro."


async def test_compose_joins_the_available_sections() -> None:
    store = MemReminders()
    await store.put(Reminder("a", "remédio", NOW.replace(hour=9), ReminderKind.REMINDER))
    await store.put(Reminder("brief-x", "ignorado", NOW, ReminderKind.REMINDER))
    text = await make(store=store, notion=True).compose()
    assert "Lembretes: remédio às 9 e 30." in text
    assert "ignorado" not in text
    assert "Tarefas do dia: Go." in text


async def test_a_raising_extra_and_a_hanging_one_are_skipped() -> None:
    async def boom() -> str | None:
        raise RuntimeError

    async def hang() -> str | None:
        await asyncio.Event().wait()

    async def fine() -> str | None:
        return "Gastos: nada."

    text = await make(DownWeather(), extra=(boom, hang, fine), timeout=0.01).compose()
    assert text.endswith("Gastos: nada.")


async def test_the_tool_is_registered_and_returns_the_briefing() -> None:
    briefing = make(DownWeather())
    assert await DailyBriefing(briefing).execute({}, "k") == await briefing.compose()
    world = (InMemoryLight(), InMemoryClimate(), InMemoryMusic(), InMemoryCalendar())
    registry = build_tool_registry(*world, InMemoryExpenses(), briefing=briefing)
    assert registry.get("daily_briefing").spec.segment == "agenda"


async def test_briefing_reminders_are_not_the_owners() -> None:
    store = MemReminders()
    await store.put(Reminder("brief-2026-12-04", "texto", NOW, ReminderKind.REMINDER))
    assert await ListReminders(store, lambda: NOW).execute({}, "k") == "nenhum lembrete"
    with pytest.raises(ReminderNotFoundError):
        await CancelReminder(store, lambda: NOW).execute({"text": "texto"}, "k")


async def run_loop(
    store: MemReminders,
    readings: list[datetime],
    schedule: BriefingSchedule = SCHEDULE,
) -> RecordingLogger:
    """Runs `run_briefing` once per wall-clock reading, then stops it."""
    log = RecordingLogger()
    clock = iter(readings)
    sleeps = 0

    async def sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps >= len(readings):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_briefing(
            make(store=store), store, schedule, lambda: next(clock), log, sleep=sleep
        )
    return log


async def test_loop_fires_once_per_day_when_the_time_is_reached() -> None:
    store = MemReminders()
    early = NOW.replace(hour=6, minute=59)
    await run_loop(store, [early, NOW, NOW + timedelta(minutes=1)])
    (brief,) = store.items.values()
    assert brief.id == "brief-2026-12-04"
    assert brief.text.startswith("Bom dia, Ana.")
    assert brief.expires_at == NOW + timedelta(hours=2)


async def test_loop_fires_once_even_after_the_device_acked() -> None:
    store = MemReminders()
    log = RecordingLogger()
    clock = iter([NOW, NOW + timedelta(seconds=30), NOW + timedelta(seconds=60)])
    sleeps = 0

    async def sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        store.items.clear()  # the ack removes it
        if sleeps >= 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_briefing(
            make(store=store), store, SCHEDULE, lambda: next(clock), log, sleep=sleep
        )
    assert store.items == {}


async def test_loop_respects_the_days() -> None:
    store = MemReminders()
    await run_loop(store, [NOW], BriefingSchedule(time(7, 0), frozenset({0, 1, 2, 3})))
    assert store.items == {}


async def test_loop_survives_a_restart_without_duplicating() -> None:
    store = MemReminders()
    await store.put(Reminder("brief-2026-12-04", "antigo", NOW, ReminderKind.REMINDER))
    await run_loop(store, [NOW])
    assert store.items["brief-2026-12-04"].text == "antigo"


async def test_loop_ignores_a_briefing_long_past_its_time() -> None:
    store = MemReminders()
    await run_loop(store, [NOW.replace(hour=15)])
    assert store.items == {}


async def test_loop_survives_a_failing_store() -> None:
    class Broken(MemReminders):
        async def all(self) -> tuple[Reminder, ...]:
            raise OSError

    log = await run_loop(Broken(), [NOW, NOW])
    assert "briefing.failed" in log.names()


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 4), "Hoje é feriado: Ponte."),
        (date(2026, 12, 11), "Próximo feriado: Ponte, sexta-feira, 11 de dezembro."),
        (date(2026, 12, 12), None),
    ],
)
async def test_the_briefing_names_the_holiday(day: date, expected: str | None) -> None:
    calendar = HolidayCalendar(InMemoryHolidays(), InMemoryState(), lambda: NOW, RecordingLogger())
    await calendar.teach(day, "Ponte", yearly=False)
    weather = InMemoryWeather()
    text = await Briefing(
        weather,
        WeatherDisplay(weather, "Goiânia, GO"),
        InMemoryCalendar(),
        MemReminders(),
        None,
        lambda: NOW,
        holidays=calendar,
    ).compose()
    if expected is None:
        assert "feriado" not in text
    else:
        assert f"4 de dezembro. {expected}" in text
