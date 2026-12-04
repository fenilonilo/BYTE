from __future__ import annotations

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.tools.catalog import build_tool_registry
from app.application.tools.push import NotifyPhone
from app.domain.exceptions import PushError
from tests.fakes.push import RecordingPush

pytestmark = pytest.mark.unit


async def test_sends_and_reports() -> None:
    push = RecordingPush()
    assert await NotifyPhone(push).execute({"text": "comprar pão"}, "k") == "enviado"
    assert push.sent == [("Byte", "comprar pão", "default")]


async def test_failed_push_is_reported_to_the_model() -> None:
    with pytest.raises(PushError):
        await NotifyPhone(RecordingPush(ok=False)).execute({"text": "x"}, "k")


def _has_tool(push: RecordingPush | None) -> bool:
    registry = build_tool_registry(
        InMemoryLight(),
        InMemoryClimate(),
        InMemoryMusic(),
        InMemoryCalendar(),
        InMemoryExpenses(),
        push=push,
    )
    return "notify_phone" in {t.spec.name for t in registry.values()}


def test_registered_only_with_a_phone() -> None:
    assert _has_tool(RecordingPush())
    assert not _has_tool(None)
