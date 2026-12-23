from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

PROUD_STREAK = 7
_PROUD_HOURS = range(9, 22)
_SLEEPY_HOURS = (23, 0, 1, 2, 3, 4, 5)
_LIVELY_HOURS = range(9, 12)


class Mood(StrEnum):
    LIVELY = "animado"
    NORMAL = "normal"
    SLEEPY = "sonolento"
    WORRIED = "preocupado"
    PROUD = "orgulhoso"


def mood(now: datetime, *, streak_days: int, server_trouble: bool) -> Mood:
    """What the screens show; it never changes what Byte does or says."""
    if server_trouble:
        return Mood.WORRIED
    if streak_days >= PROUD_STREAK and now.hour in _PROUD_HOURS:
        return Mood.PROUD
    if now.hour in _SLEEPY_HOURS:
        return Mood.SLEEPY
    if now.hour in _LIVELY_HOURS:
        return Mood.LIVELY
    return Mood.NORMAL
