from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain.briefing import (
    cap,
    date_words,
    events_line,
    greeting,
    reminders_line,
    tasks_line,
    weather_line,
)
from app.domain.reminders import Reminder, ReminderKind
from app.domain.routine import RoutineTask
from app.domain.weather import (
    Condition,
    CurrentWeather,
    DailyForecast,
    Forecast,
    HourlyPoint,
    Place,
)
from app.domain.world import CalendarEvent

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 7, 30, tzinfo=UTC)
TODAY = NOW.date()


def forecast(rain: int, rain_at_hour: int | None = None) -> Forecast:
    hours = tuple(
        HourlyPoint(
            NOW.replace(hour=h, minute=0),
            20.0,
            80 if h == rain_at_hour else 0,
            Condition.CLEAR,
            is_day=True,
        )
        for h in range(24)
    )
    day = DailyForecast(TODAY, Condition.RAIN, 17.4, 26.6, rain)
    current = CurrentWeather(23.2, 24.0, 80, 10.0, Condition.CLEAR, raining=False, is_day=True)
    return Forecast(Place("Goiânia", "Goiás", "Brasil", 0, 0), current, hours, (day,))


def test_greeting_follows_the_hour() -> None:
    assert greeting(NOW) == "Bom dia."
    assert greeting(NOW.replace(hour=14), "Ana") == "Boa tarde, Ana."
    assert greeting(NOW.replace(hour=21)) == "Boa noite."


def test_date_in_words() -> None:
    assert date_words(date(2026, 12, 3)) == "quinta-feira, 3 de dezembro"


def test_weather_without_rain_has_no_warning() -> None:
    assert weather_line(forecast(49), TODAY) == (
        "Em Goiânia, agora 23 graus. Hoje, mínima de 17 e máxima de 27."
    )


def test_weather_warns_of_rain_with_the_hour() -> None:
    line = weather_line(forecast(60, rain_at_hour=15), TODAY)
    assert line.endswith("Chance de chuva de 60 por cento, mais provável às 15 horas.")


def test_weather_warns_of_rain_without_an_hour() -> None:
    assert weather_line(forecast(50), TODAY).endswith("Chance de chuva de 50 por cento.")


def test_weather_without_today_keeps_only_the_current_part() -> None:
    assert weather_line(forecast(90), TODAY + timedelta(days=9)) == "Em Goiânia, agora 23 graus."


def test_events_count_and_first_five() -> None:
    events = [
        CalendarEvent(f"e{i}", f"item {i}", NOW.replace(hour=8 + i, minute=0), 30) for i in range(7)
    ]
    line = events_line(events)
    assert line is not None
    assert line.startswith("Na agenda, 7 compromissos: item 0 às 8 horas;")
    assert "item 4" in line
    assert "item 5" not in line
    assert events_line([]) is None
    assert events_line(events[:1]) == "Na agenda, 1 compromisso: item 0 às 8 horas."


def test_reminders_only_today() -> None:
    mine = Reminder("a", "remédio", NOW.replace(hour=9, minute=15), ReminderKind.REMINDER)
    later = Reminder("b", "outro dia", NOW + timedelta(days=1), ReminderKind.REMINDER)
    assert reminders_line([mine, later], NOW) == "Lembretes: remédio às 9 e 15."
    assert reminders_line([later], NOW) is None


def task(start: str, title: str, status: str) -> RoutineTask:
    return RoutineTask(TODAY, start, None, title, "Go", status, "", "")


def test_tasks_skip_done_and_order_by_time() -> None:
    tasks = [task("19:00", "Go", "Planejada"), task("06:00", "Corrida", "Feita")]
    assert (
        tasks_line([*tasks, task("08:00", "Estudo", "Planejada")]) == "Tarefas do dia: Estudo, Go."
    )
    assert tasks_line(tasks[1:]) is None


def test_cap_cuts_at_a_sentence() -> None:
    text = "Primeira frase. Segunda frase longa. Terceira."
    assert cap(text, 100) == text
    assert cap(text, 30) == "Primeira frase."
    assert cap("x" * 50, 20) == "x" * 20 + "."
