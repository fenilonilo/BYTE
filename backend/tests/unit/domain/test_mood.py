from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.domain.mood import Mood, mood


@pytest.mark.unit
@pytest.mark.parametrize(
    ("hour", "streak", "trouble", "expected"),
    [
        (3, 30, True, Mood.WORRIED),
        (9, 7, False, Mood.PROUD),
        (21, 7, False, Mood.PROUD),
        (22, 7, False, Mood.NORMAL),
        (8, 7, False, Mood.NORMAL),
        (10, 6, False, Mood.LIVELY),
        (12, 0, False, Mood.NORMAL),
        (22, 0, False, Mood.NORMAL),
        (23, 0, False, Mood.SLEEPY),
        (5, 30, False, Mood.SLEEPY),
        (6, 0, False, Mood.NORMAL),
    ],
)
def test_mood(hour: int, streak: int, trouble: bool, expected: Mood) -> None:
    now = datetime(2026, 12, 23, hour, 0, tzinfo=UTC)
    assert mood(now, streak_days=streak, server_trouble=trouble) is expected


@pytest.mark.unit
def test_the_words() -> None:
    assert [m.value for m in Mood] == [
        "animado",
        "normal",
        "sonolento",
        "preocupado",
        "orgulhoso",
    ]
