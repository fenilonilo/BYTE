from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.finance import reais_words
from app.domain.reminders import spoken_time

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date, datetime

    from app.domain.finance import Bill
    from app.domain.holidays import Holiday
    from app.domain.reminders import Reminder
    from app.domain.routine import RoutineTask
    from app.domain.weather import Forecast
    from app.domain.world import CalendarEvent

MAX_CHARS = 700
MAX_ITEMS = 5
NOON, EVENING = 12, 18
RAIN_WARNING = 50  # percent
WEEKDAYS = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)
MONTHS = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)


def greeting(now: datetime, owner: str = "") -> str:
    word = "Bom dia" if now.hour < NOON else "Boa tarde" if now.hour < EVENING else "Boa noite"
    return f"{word}, {owner}." if owner else f"{word}."


def date_words(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day.day} de {MONTHS[day.month - 1]}"


def holiday_line(holiday: Holiday, today: date) -> str:
    if holiday.day == today:
        return f"Hoje é feriado: {holiday.name}."
    return f"Próximo feriado: {holiday.name}, {date_words(holiday.day)}."


def weather_line(forecast: Forecast, today: date) -> str:
    c = forecast.current
    parts = [f"Em {forecast.place.name}, agora {round(c.temperature)} graus."]
    day = next((d for d in forecast.days if d.day == today), None)
    if day is None:
        return parts[0]
    parts.append(f"Hoje, mínima de {round(day.low)} e máxima de {round(day.high)}.")
    if day.rain_chance >= RAIN_WARNING:
        parts.append(
            f"Chance de chuva de {day.rain_chance} por cento{_rain_hour(forecast, today)}."
        )
    return " ".join(parts)


def _rain_hour(forecast: Forecast, today: date) -> str:
    wet = next(
        (h for h in forecast.hours if h.time.date() == today and h.rain_chance >= RAIN_WARNING),
        None,
    )
    return f", mais provável {spoken_time(wet.time)}" if wet else ""


def events_line(events: Sequence[CalendarEvent]) -> str | None:
    if not events:
        return None
    count = f"{len(events)} compromisso{'s' if len(events) > 1 else ''}"
    shown = "; ".join(f"{e.title} {spoken_time(e.start)}" for e in events[:MAX_ITEMS])
    return f"Na agenda, {count}: {shown}."


def reminders_line(reminders: Sequence[Reminder], now: datetime) -> str | None:
    today = [r for r in reminders if r.at.astimezone(now.tzinfo).date() == now.date()]
    if not today:
        return None
    shown = "; ".join(
        f"{r.text} {spoken_time(r.at.astimezone(now.tzinfo))}"
        for r in sorted(today, key=lambda r: r.at)[:MAX_ITEMS]
    )
    return f"Lembretes: {shown}."


def tasks_line(tasks: Sequence[RoutineTask]) -> str | None:
    pending = [t for t in sorted(tasks, key=lambda t: t.start) if t.status != "Feita"]
    if not pending:
        return None
    return f"Tarefas do dia: {', '.join(t.title for t in pending[:MAX_ITEMS])}."


def bills_line(bills: Sequence[Bill], today: date, days: int = 3) -> str | None:
    """'Contas a vencer: Unimed, 380 reais, dia 12.' for bills due from today up to `days` ahead."""
    due = sorted(
        (b for b in bills if 0 <= (b.due - today).days <= days),
        key=lambda b: (b.due, b.description),
    )
    if not due:
        return None
    items = "; ".join(
        f"{b.description}, {reais_words(b.amount_cents)}, dia {b.due.day}" for b in due[:MAX_ITEMS]
    )
    return f"Contas a vencer: {items}."


def cap(text: str, limit: int = MAX_CHARS) -> str:
    """Cut at the last whole sentence that fits, so Piper never reads half a phrase."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    end = max(head.rfind(". "), head.rfind(".") if head.endswith(".") else -1)
    return head[: end + 1] if end > 0 else head.rstrip(" ,;") + "."
