from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain.actions import Repeat, ScheduledAction, next_occurrence

SP = ZoneInfo("America/Sao_Paulo")
NY = ZoneInfo("America/New_York")


def at(y: int, m: int, d: int, h: int, mi: int = 0, *, tz: ZoneInfo = SP) -> datetime:
    return datetime(y, m, d, h, mi, tzinfo=tz)


@pytest.mark.unit
def test_one_shot_has_no_next() -> None:
    assert next_occurrence(at(2026, 10, 21, 7), Repeat.NONE, at(2026, 10, 21, 7)) is None


@pytest.mark.unit
def test_daily_goes_to_tomorrow() -> None:
    start = at(2026, 10, 21, 6, 50)
    assert next_occurrence(start, Repeat.DAILY, start) == at(2026, 10, 22, 6, 50)


@pytest.mark.unit
def test_friday_weekdays_skips_to_monday() -> None:
    friday = at(2026, 10, 23, 6, 50)  # 2026-10-23 is a Friday
    assert next_occurrence(friday, Repeat.WEEKDAYS, friday) == at(2026, 10, 26, 6, 50)


@pytest.mark.unit
def test_weekends_from_a_weekday_goes_to_saturday() -> None:
    wed = at(2026, 10, 21, 9)
    assert next_occurrence(wed, Repeat.WEEKENDS, wed) == at(2026, 10, 24, 9)


@pytest.mark.unit
def test_server_off_for_days_lands_in_the_future_not_in_the_past() -> None:
    start = at(2026, 10, 1, 6, 50)
    now = at(2026, 10, 21, 12)
    assert next_occurrence(start, Repeat.DAILY, now) == at(2026, 10, 22, 6, 50)


@pytest.mark.unit
def test_same_day_when_the_time_is_still_ahead() -> None:
    start = at(2026, 10, 1, 18)
    assert next_occurrence(start, Repeat.DAILY, at(2026, 10, 21, 9)) == at(2026, 10, 21, 18)


@pytest.mark.unit
def test_keeps_wall_clock_across_dst() -> None:
    before = at(2026, 3, 7, 9, tz=NY)  # US clocks go forward on 2026-03-08
    after = next_occurrence(before, Repeat.DAILY, before)
    assert after == at(2026, 3, 8, 9, tz=NY)
    assert after is not None
    assert after.astimezone(UTC) - before.astimezone(UTC) == timedelta(hours=23)


@pytest.mark.unit
def test_stored_offset_is_read_in_the_owner_zone() -> None:
    fixed = datetime.fromisoformat("2026-03-07T09:00:00-05:00")  # what a JSON file gives back
    assert next_occurrence(fixed, Repeat.DAILY, at(2026, 3, 7, 10, tz=NY)) == at(
        2026, 3, 8, 9, tz=NY
    )


@pytest.mark.unit
def test_due_and_stale() -> None:
    a = ScheduledAction("x", "set_light", {}, at(2026, 10, 21, 7), "luz")
    assert not a.is_due(at(2026, 10, 21, 6, 59))
    assert a.is_due(at(2026, 10, 21, 7))
    assert not a.is_stale(at(2026, 10, 21, 7, 10))
    assert a.is_stale(at(2026, 10, 21, 7, 11))
