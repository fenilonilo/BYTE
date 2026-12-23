from __future__ import annotations

from datetime import time, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_state import JsonState
from app.application.notice_desk import NoticeDesk
from app.application.reminder_hub import ReminderHub
from app.domain.reminders import ReminderKind
from tests.unit.application.test_reminder_hub import NOW, Device, EchoSpeech, Harness, due

if TYPE_CHECKING:
    from pathlib import Path

    from app.domain.reminders import Reminder

pytestmark = pytest.mark.unit

AUDIO = b"\x01\x00" * 100
TEN_MINUTES = timedelta(minutes=10)


class Gate(Harness):
    """A hub with a desk whose quiet hours, focus and live conversation a test can flip."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        self.talking = False
        self.focused = False
        self.desk = NoticeDesk(
            JsonState(tmp_path / "state"),
            lambda: NOW,
            None,
            talking=lambda: self.talking,
            away=self.away,  # away must not hold a voice message
            focused=self._focus,
        )
        self.hub = ReminderHub(self.store, EchoSpeech(), self.calendar, self.log, desk=self.desk)
        self.device = Device()
        self.hub.attach(self.device)

    async def away(self) -> bool:
        return True

    async def _focus(self) -> bool:
        return self.focused

    def add(self, *, urgent: bool = False, audio: bytes = AUDIO) -> str:
        rid = self.hub.voice.add(audio, at=NOW, urgent=urgent)
        assert rid is not None
        return rid

    def heard(self) -> list[str]:
        return [rid for rid, _, _ in self.device.got]


async def test_the_recording_goes_to_the_device_once_and_never_to_the_store(
    tmp_path: Path,
) -> None:
    g = Gate(tmp_path)
    rid = g.add()
    await g.hub.tick(NOW)
    await g.hub.tick(NOW)
    assert g.device.got == [(rid, ReminderKind.REMINDER, AUDIO)]
    assert rid.startswith("voice-")
    assert await g.ids() == []
    await g.hub.ack(rid)
    g.hub.attach(g.device)
    await g.hub.tick(NOW)
    assert len(g.device.got) == 1


async def test_an_alarm_then_the_voice_message_then_the_rest(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    await g.store.put(due("r1"))
    alarm: Reminder = due("a1")
    await g.store.put(type(alarm)("a1", "acorda", NOW, ReminderKind.ALARM))
    rid = g.add()
    await g.hub.tick(NOW)
    assert g.heard() == ["a1", rid, "r1"]


async def test_the_next_message_waits_for_the_ack_of_the_first(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    first, second = g.add(), g.add()
    await g.hub.tick(NOW)
    await g.hub.tick(NOW)
    assert g.heard() == [first]
    await g.hub.ack(first)
    await g.hub.tick(NOW)
    assert g.heard() == [first, second]


async def test_at_most_five_wait(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    for _ in range(5):
        g.add()
    assert g.hub.voice.add(AUDIO, at=NOW, urgent=False) is None


async def test_now_passes_focus_and_the_quiet_day_but_not_a_conversation(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    await g.desk.quiet_today(True)
    g.focused = True
    held, urgent = g.add(), g.add(urgent=True)
    g.talking = True
    await g.hub.tick(NOW)
    assert g.heard() == []
    g.talking = False
    await g.hub.tick(NOW)
    assert g.heard() == [urgent]  # a held one does not block it
    assert held not in g.heard()


async def test_quiet_hours_hold_it(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    g.hub = ReminderHub(
        g.store,
        EchoSpeech(),
        g.calendar,
        g.log,
        desk=NoticeDesk(
            JsonState(tmp_path / "s2"),
            lambda: NOW,
            (time(11), time(13)),
            talking=lambda: False,
            away=g.away,
        ),
    )
    g.hub.attach(g.device)
    g.add()
    await g.hub.tick(NOW)
    assert g.heard() == []


async def test_dropped_after_ten_minutes_without_a_trace(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    g.talking = True
    rid = g.add()
    await g.hub.tick(NOW + TEN_MINUTES)
    g.talking = False
    await g.hub.tick(NOW + TEN_MINUTES)
    assert g.heard() == []
    assert await g.ids() == []
    assert await g.desk.missed_items() == ()
    assert await g.desk.held() == frozenset()
    dropped = [f for _, e, f in g.log.events if e == "voice_message.dropped"]
    assert dropped == [{"reminder_id": rid, "reason": "expired"}]


async def test_a_device_that_cannot_take_it_gets_two_tries(tmp_path: Path) -> None:
    g = Gate(tmp_path)
    g.add()
    for _ in range(4):
        g.hub.attach(g.device)  # the link dropped and came back without an ack
        await g.hub.tick(NOW)
    assert len(g.device.got) == 2
    assert g.log.names().count("voice_message.dropped") == 1
