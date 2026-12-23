from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

import pytest

from app.domain.exceptions import ConfigError
from app.domain.notices import (
    MAX_SPONTANEOUS,
    NoticeClass,
    NoticeContext,
    Route,
    day_end,
    day_key,
    kind_of,
    merged,
    notice_class,
    parse_window,
    quiet_now,
    route,
)
from app.domain.reminders import Reminder, ReminderKind

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def note(rid: str, kind: ReminderKind = ReminderKind.REMINDER, **extra: object) -> Reminder:
    return Reminder(rid, "texto", NOW, kind, **extra)  # pyright: ignore[reportArgumentType]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("rid", "expected"),
    [
        ("3fa9c1", NoticeClass.OWNER),
        ("cal-x-1", NoticeClass.OWNER),
        ("say-1", NoticeClass.OWNER),
        ("doc-1", NoticeClass.SCHEDULED),
        ("brief-2026-12-22", NoticeClass.SCHEDULED),
        ("nudge-2026-12-22", NoticeClass.SCHEDULED),
        ("block-go-2026-12-22", NoticeClass.SCHEDULED),
        ("week-2026-52", NoticeClass.SCHEDULED),
        ("act-a-1", NoticeClass.SCHEDULED),
        ("muse-1", NoticeClass.SCHEDULED),
        ("held-1", NoticeClass.SCHEDULED),
        ("auto-bill-1", NoticeClass.SPONTANEOUS),
    ],
)
def test_class_comes_from_the_id(rid: str, expected: NoticeClass) -> None:
    assert notice_class(note(rid)) is expected


@pytest.mark.unit
def test_an_alarm_is_always_the_owners() -> None:
    assert notice_class(note("auto-x-1", ReminderKind.ALARM)) is NoticeClass.OWNER


@pytest.mark.unit
@pytest.mark.parametrize("rid", ["auto-bill-1", "held-1", "doc-1"])
def test_code_made_notices_are_not_in_the_owners_list(rid: str) -> None:
    assert not note(rid).is_owned


def ctx(
    quiet: bool = False, talking: bool = False, away: bool = False, n: int = 0
) -> NoticeContext:
    return NoticeContext(quiet, talking, away, n)


FULL = MAX_SPONTANEOUS


@pytest.mark.unit
@pytest.mark.parametrize(
    ("rid", "context", "expected"),
    [
        ("mine", ctx(True, True, True, FULL), Route.DELIVER),
        ("brief-1", ctx(), Route.DELIVER),
        ("brief-1", ctx(quiet=True, away=True), Route.HOLD),
        ("brief-1", ctx(talking=True, away=True), Route.HOLD),
        ("brief-1", ctx(away=True, n=FULL), Route.PHONE),
        ("brief-1", ctx(n=FULL), Route.DELIVER),
        ("auto-a-1", ctx(n=FULL - 1), Route.DELIVER),
        ("auto-a-1", ctx(n=FULL), Route.HOLD),
        ("auto-a-1", ctx(away=True, n=FULL), Route.HOLD),
        ("auto-a-1", ctx(away=True), Route.PHONE),
    ],
)
def test_route_order(rid: str, context: NoticeContext, expected: Route) -> None:
    assert route(note(rid), context) is expected


@pytest.mark.unit
def test_away_without_phone_fallback_is_held() -> None:
    assert route(note("muse-1", phone_fallback=False), ctx(away=True)) is Route.HOLD


@pytest.mark.unit
@pytest.mark.parametrize(
    ("window", "at", "expected"),
    [
        ((time(13), time(14)), time(13, 0), True),
        ((time(13), time(14)), time(14, 0), False),
        ((time(13), time(14)), time(12, 59), False),
        ((time(22), time(7)), time(23, 30), True),
        ((time(22), time(7)), time(6, 59), True),
        ((time(22), time(7)), time(7, 0), False),
        ((time(22), time(7)), time(12, 0), False),
        (None, time(3, 0), False),
    ],
)
def test_quiet_window(window: tuple[time, time] | None, at: time, expected: bool) -> None:
    assert quiet_now(window, datetime.combine(NOW.date(), at, UTC)) is expected


@pytest.mark.unit
def test_window_parsing() -> None:
    assert parse_window("") is None
    assert parse_window("22:00-07:30") == (time(22), time(7, 30))
    for bad in ("22-07", "25:00-07:00", "22:00", "22:00-22:00"):
        with pytest.raises(ConfigError):
            parse_window(bad)


@pytest.mark.unit
def test_the_day_turns_at_five() -> None:
    two_am = NOW.replace(hour=2)
    assert day_end(two_am) == NOW.replace(hour=5)
    assert day_end(NOW.replace(hour=5)) == NOW.replace(hour=5) + timedelta(days=1)
    assert day_key(NOW.replace(hour=23, minute=30)) == day_key(NOW + timedelta(hours=14))
    assert day_key(two_am) != day_key(NOW.replace(hour=5))


@pytest.mark.unit
def test_kind_is_the_word_after_auto() -> None:
    assert kind_of("auto-bill-2026-12-22") == "bill"


@pytest.mark.unit
def test_merged_notice_joins_texts_and_keeps_the_last_expiry() -> None:
    a = Reminder("brief-1", "A.", NOW, ReminderKind.REMINDER, NOW + timedelta(hours=1))
    b = Reminder("muse-1", "B", NOW, ReminderKind.REMINDER, NOW + timedelta(hours=2), False)
    one = merged((a, b), NOW, "Enquanto você estava ocupado")
    assert one == Reminder(
        f"held-{int(NOW.timestamp())}",
        "Enquanto você estava ocupado: A. B.",
        NOW,
        ReminderKind.REMINDER,
        NOW + timedelta(hours=2),
        phone_fallback=True,
    )
    assert merged((b, b), NOW, "x").phone_fallback is False
    assert merged((a, note("brief-2")), NOW, "x").expires_at is None


@pytest.mark.unit
def test_focus_holds_what_byte_would_say_on_its_own_but_not_the_owners() -> None:
    focused = NoticeContext(
        quiet=False, talking=False, away=True, spontaneous_today=0, focused=True
    )
    own = Reminder(
        "focus-1", "Foco encerrado.", datetime(2026, 12, 22, tzinfo=UTC), ReminderKind.REMINDER
    )
    alarm = replace(own, id="brief-1", kind=ReminderKind.ALARM)
    assert route(own, focused) is Route.DELIVER
    assert route(alarm, focused) is Route.DELIVER
    assert route(replace(own, id="brief-1"), focused) is Route.HOLD
    assert route(replace(own, id="auto-bill-1"), focused) is Route.HOLD
    assert not own.is_owned
