from __future__ import annotations

import asyncio
from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_state import JsonState
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.application import reminder_hub
from app.application.notice_desk import NoticeDesk
from app.application.presence import Presence
from app.application.reminder_hub import ReminderHub, ReminderListener
from app.domain.phrases import PHRASES, Phrases
from app.domain.reminders import Reminder, ReminderKind
from app.ports.speech import SpeechPort
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping
    from pathlib import Path

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TEN = timedelta(minutes=10)
MINUTE = timedelta(minutes=1)


class Speech(SpeechPort):
    async def synthesize(self, text: str) -> bytes:
        return text.encode()


class Device(ReminderListener):
    def __init__(self) -> None:
        self.got: list[str] = []
        self.said: list[str] = []

    async def push(self, reminder: Reminder, audio: bytes) -> None:
        self.got.append(reminder.id)
        self.said.append(reminder.text)


class BrokenState(JsonState):
    broken = False
    before_read: Callable[[], Awaitable[None]] | None = None

    async def read(self, key: str) -> dict[str, object]:
        hook, self.before_read = self.before_read, None
        if hook is not None:
            await hook()
        if self.broken:
            raise OSError("disk")
        return await super().read(key)

    async def write(self, key: str, value: Mapping[str, object]) -> None:
        if self.broken:
            raise OSError("disk")
        await super().write(key, value)


class World:
    def __init__(self, tmp_path: Path, window: tuple[time, time] | None = None) -> None:
        self.tmp_path = tmp_path
        self.window = window
        self.now = NOW
        self.talking = False
        self.away = False
        self.phone = RecordingPush()
        self.log = RecordingLogger()
        self.phrases = Phrases(lambda _n: 0)
        self.device = Device()
        self.asked: list[str] = []
        self.ask_error: Exception | None = None
        self.boot()

    def boot(self, *, phone: bool = True) -> None:
        """A process start: everything is rebuilt from the files."""

        async def away() -> bool:
            return self.away

        async def asked(rid: str) -> None:
            if self.ask_error is not None:
                raise self.ask_error
            self.asked.append(rid)

        self.store = JsonReminderStore(self.tmp_path / "r.json")
        self.state = BrokenState(self.tmp_path / "state")
        self.desk = NoticeDesk(
            self.state,
            lambda: self.now,
            self.window,
            talking=lambda: self.talking,
            away=away,
        )
        self.hub = ReminderHub(
            self.store,
            Speech(),
            InMemoryCalendar(),
            self.log,
            phone=self.phone if phone else None,
            desk=self.desk,
            asked=asked,
            phrases=self.phrases,
        )
        self.hub.attach(self.device)

    async def put(
        self,
        rid: str,
        text: str = "",
        *,
        at: datetime | None = None,
        expires: datetime | None = None,
        fallback: bool = True,
    ) -> None:
        await self.store.put(
            Reminder(rid, text or rid, at or self.now, ReminderKind.REMINDER, expires, fallback)
        )

    async def tick(self, at: datetime | None = None) -> None:
        self.now = at or self.now
        await self.hub.tick(self.now)

    async def ids(self) -> list[str]:
        return [r.id for r in await self.store.all()]

    async def missed(self) -> list[str]:
        return [m.text for m in await self.desk.take_missed()]


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.mark.unit
async def test_a_conversation_holds_from_speaker_and_phone(w: World) -> None:
    w.talking = True
    await w.put("brief-1")
    await w.put("mine")
    await w.tick()
    await w.tick(NOW + TEN)
    assert w.device.got == ["mine"]
    assert w.phone.sent == []
    w.device.got.clear()
    w.hub.detach(w.device)
    await w.tick()
    assert [s[1] for s in w.phone.sent] == ["mine"]  # the 60 s fallback is gated too
    assert await w.ids() == ["brief-1"]
    assert w.log.names().count("notices.held") == 1


@pytest.mark.unit
async def test_two_held_notices_are_spoken_as_one_after_the_conversation(w: World) -> None:
    w.talking = True
    await w.put("brief-1", "A.")
    await w.put("week-1", "B", at=NOW + MINUTE)
    await w.tick(NOW + MINUTE)
    w.talking = False
    await w.tick(NOW + TEN)
    assert w.device.said == ["Enquanto você estava ocupado: A. B."]
    assert await w.ids() == w.device.got
    assert w.device.got[0].startswith("held-")


@pytest.mark.unit
async def test_one_held_notice_goes_out_as_it_is(w: World) -> None:
    w.talking = True
    await w.put("brief-1")
    await w.tick()
    w.talking = False
    await w.tick(NOW + TEN)
    assert w.device.got == ["brief-1"]


@pytest.mark.unit
async def test_fresh_notices_due_together_are_not_merged(w: World) -> None:
    await w.put("brief-1")
    await w.put("week-1")
    await w.tick()
    assert w.device.got == ["brief-1", "week-1"]


@pytest.mark.unit
async def test_a_merged_notice_waits_as_it_is(w: World) -> None:
    w.boot(phone=False)
    w.hub.detach(w.device)
    w.talking = True
    await w.put("brief-1", "A")
    await w.put("week-1", "B")
    await w.tick()
    w.talking = False
    await w.tick(NOW + MINUTE)
    (held,) = await w.ids()
    w.talking = True
    w.hub.attach(w.device)
    await w.tick(NOW + MINUTE * 2)
    assert w.device.got == []
    w.talking = False
    await w.tick(NOW + TEN)
    assert w.device.got == [held]


@pytest.mark.unit
async def test_what_the_merge_had_to_cut_is_kept_as_missed(w: World) -> None:
    w.talking = True
    await w.put("brief-1", "A" * 600 + ".")
    await w.put("week-1", "segundo aviso " * 10)
    await w.tick()
    w.talking = False
    await w.tick(NOW + TEN)
    assert await w.missed() == ["segundo aviso " * 10]


@pytest.mark.unit
async def test_quiet_hours_hold_and_then_speak(tmp_path: Path) -> None:
    w = World(tmp_path, (time(11), time(13)))
    await w.put("brief-1")
    await w.tick()
    w.boot()
    assert w.device.got == []
    await w.tick(NOW + timedelta(hours=1))
    assert w.device.got == ["brief-1"]


@pytest.mark.unit
async def test_quiet_day_at_2am_ends_at_five_and_drops_to_missed(w: World) -> None:
    w.now = NOW.replace(hour=2)
    await w.desk.quiet_today(True)
    await w.put("brief-1", "A")
    w.talking = True  # held by both: the quiet day wins
    await w.tick(NOW.replace(hour=4, minute=59))
    assert await w.ids() == ["brief-1"]
    w.boot()
    w.talking = False
    await w.tick(NOW.replace(hour=5))
    assert w.device.got == []
    assert w.phone.sent == []
    assert await w.ids() == []
    assert await w.missed() == ["A"]
    await w.put("week-1")
    await w.tick(NOW.replace(hour=5, minute=1))
    assert w.device.got == ["week-1"]


@pytest.mark.unit
async def test_quiet_day_keeps_the_owners_reminders(w: World) -> None:
    await w.desk.quiet_today(True)
    await w.put("mine")
    await w.tick()
    assert w.device.got == ["mine"]


@pytest.mark.unit
async def test_pode_falar_sends_what_the_quiet_day_held_to_missed(w: World) -> None:
    await w.desk.quiet_today(True)
    await w.put("brief-1", "A")
    await w.tick()
    w.now = NOW + MINUTE
    assert await w.desk.quiet_today(False) is True
    await w.tick()
    assert w.device.got == []
    assert await w.missed() == ["A"]


@pytest.mark.unit
async def test_pode_falar_with_nothing_held_offers_nothing(w: World) -> None:
    await w.desk.quiet_today(True)
    w.now = NOW + MINUTE
    assert await w.desk.quiet_today(False) is False


@pytest.mark.unit
async def test_pode_falar_without_a_quiet_day_keeps_conversation_holds(w: World) -> None:
    w.talking = True
    await w.put("brief-1")
    await w.tick()
    w.now = NOW + MINUTE
    assert await w.desk.quiet_today(False) is False
    w.talking = False
    await w.tick()
    assert w.device.got == ["brief-1"]


@pytest.mark.unit
async def test_only_three_spontaneous_a_day(w: World) -> None:
    for n in range(4):
        await w.put(f"auto-bill-{n}")
    await w.tick()
    assert w.device.got == ["auto-bill-0", "auto-bill-1", "auto-bill-2"]
    for rid in w.device.got:
        await w.hub.ack(rid)
    w.boot()
    await w.tick(NOW.replace(hour=23, minute=30))
    await w.tick(NOW.replace(hour=0, minute=1) + timedelta(days=1))
    assert await w.ids() == ["auto-bill-3"]
    w.device.got.clear()
    await w.tick(NOW.replace(hour=5) + timedelta(days=1))
    assert w.device.got == ["auto-bill-3"]


@pytest.mark.unit
async def test_an_unacked_third_notice_is_sent_again(w: World) -> None:
    for n in range(2):
        await w.put(f"auto-bill-{n}")
        await w.tick()
        await w.hub.ack(f"auto-bill-{n}")
    await w.put("auto-bill-2")
    await w.tick()
    w.hub.detach(w.device)
    w.hub.attach(w.device)
    await w.tick()
    assert w.device.got.count("auto-bill-2") == 2


@pytest.mark.unit
async def test_merged_spontaneous_notices_count(w: World) -> None:
    w.talking = True
    for n in range(4):
        await w.put(f"auto-bill-{n}")
    await w.tick()
    w.talking = False
    await w.tick(NOW + MINUTE)
    assert len(w.device.got) == 1
    assert await w.ids() == ["auto-bill-3", w.device.got[0]]
    assert (await w.desk.context()).spontaneous_today == 3


@pytest.mark.unit
async def test_a_notice_over_the_limit_expires_into_missed(w: World) -> None:
    for n in range(4):
        await w.put(f"auto-bill-{n}", expires=NOW + TEN)
    await w.tick()
    for rid in w.device.got:
        await w.hub.ack(rid)
    await w.tick(NOW + TEN)
    assert await w.missed() == ["auto-bill-3"]
    assert await w.ids() == []


@pytest.mark.unit
async def test_what_expires_sent_but_never_acked_is_missed(w: World) -> None:
    await w.put("brief-1", expires=NOW + TEN)
    await w.tick()  # sent, and the link died: no ack ever comes
    await w.put("mine", expires=NOW)
    await w.tick(NOW + TEN)
    assert await w.ids() == []
    assert await w.missed() == ["brief-1"]


@pytest.mark.unit
async def test_an_ack_during_a_tick_is_not_spoken_again(w: World) -> None:
    await w.put("mine")
    await w.tick()

    async def ack() -> None:
        await w.hub.ack("mine")

    w.state.before_read = ack
    await w.tick()
    assert w.device.got == ["mine"]
    assert await w.ids() == []


@pytest.mark.unit
async def test_an_ack_while_another_is_being_said_is_not_spoken_again(w: World) -> None:
    class AckingDevice(Device):
        async def push(self, reminder: Reminder, audio: bytes) -> None:
            await super().push(reminder, audio)
            if reminder.id == "first":
                await w.hub.ack("second")

    device = AckingDevice()
    w.hub.attach(device)
    await w.put("second", at=NOW - MINUTE)
    await w.tick()
    await w.put("first", at=NOW - TEN)  # sorts before the one already sent
    await w.tick()
    assert device.got == ["second", "first"]


@pytest.mark.unit
async def test_a_link_that_never_takes_the_bytes_does_not_stall_the_hub(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    class DeadDevice(Device):
        async def push(self, reminder: Reminder, audio: bytes) -> None:
            await asyncio.Event().wait()

    monkeypatch.setattr(reminder_hub, "PUSH_TIMEOUT", 0.01)
    w.hub.attach(DeadDevice())
    await w.put("mine")
    await asyncio.wait_for(w.tick(), 1)
    w.hub.attach(w.device)
    await w.tick()
    assert w.device.got == ["mine"]


@pytest.mark.unit
async def test_away_goes_to_the_phone_at_once(w: World) -> None:
    w.away = True
    await w.put("brief-1")
    await w.tick()
    assert w.device.got == []
    assert [s[1] for s in w.phone.sent] == ["brief-1"]
    assert await w.ids() == []


@pytest.mark.unit
@pytest.mark.parametrize(("phone", "fallback"), [(False, True), (True, False)])
async def test_away_with_no_way_to_the_phone_holds(w: World, phone: bool, fallback: bool) -> None:
    w.boot(phone=phone)
    w.away = True
    await w.put("muse-1", fallback=fallback)
    await w.tick()
    assert w.device.got == []
    assert w.phone.sent == []
    assert await w.ids() == ["muse-1"]


@pytest.mark.unit
async def test_away_owner_reminder_is_spoken_and_copied_once(w: World) -> None:
    w.away = True
    await w.put("mine")
    await w.tick()
    await w.tick(NOW + TEN)
    w.hub.detach(w.device)
    await w.tick(NOW + TEN * 2)
    assert w.device.got == ["mine"]
    assert [s[1] for s in w.phone.sent] == ["mine"]


@pytest.mark.unit
async def test_a_failed_copy_is_retried(w: World) -> None:
    w.away = True
    w.phone.ok = False
    await w.put("mine")
    await w.tick()
    await w.hub.ack("mine")  # spoken to an empty house: the phone still has to get it
    w.phone.ok = True
    await w.tick(NOW + TEN)
    await w.tick(NOW + TEN * 2)
    assert len(w.phone.sent) == 2


@pytest.mark.unit
async def test_a_broken_desk_delivers_everything(tmp_path: Path) -> None:
    w = World(tmp_path, (time(11), time(13)))
    await w.put("brief-1")
    await w.put("auto-a-1")
    await w.put("week-1", expires=NOW)
    w.state.broken = True
    await w.tick()
    assert w.device.got == ["brief-1", "auto-a-1"]
    await w.hub.ack("brief-1")
    assert await w.ids() == ["auto-a-1"]
    errors = [f for _, name, f in w.log.events if name == "notices.desk_failed"]
    assert errors == [{"error": "OSError"}]


@pytest.mark.unit
async def test_logs_name_class_and_route_but_never_the_text(w: World) -> None:
    await w.put("brief-1", "segredo")
    await w.tick()
    w.talking = True
    await w.put("week-1", "segredo")
    await w.tick()
    assert "segredo" not in str(w.log.events)
    held = {"reminder_id": "week-1", "notice": "scheduled", "route": "hold"}
    assert ("info", "notices.held", held) in w.log.events


@pytest.mark.unit
async def test_missed_keeps_the_last_twenty(w: World) -> None:
    for n in range(25):
        await w.desk.missed(Reminder(f"auto-a-{n}", str(n), NOW, ReminderKind.REMINDER))
    taken = await w.desk.take_missed()
    assert [m.text for m in taken] == [str(n) for n in range(5, 25)]
    assert taken[0].at == NOW
    assert await w.desk.take_missed() == ()


@pytest.mark.unit
async def test_mute_the_last_spontaneous_kind(w: World) -> None:
    assert await w.desk.last_kind() is None
    await w.put("auto-bill-1")
    await w.tick()
    await w.hub.ack("auto-bill-1")
    w.boot()
    assert await w.desk.last_kind() == "bill"
    await w.desk.mute("bill", 30)
    w.now = NOW + timedelta(days=29)
    assert await w.desk.is_muted("bill")
    w.now = NOW + timedelta(days=31)
    assert not await w.desk.is_muted("bill")
    assert not await w.desk.is_muted("rain")


@pytest.mark.unit
async def test_a_reported_away_sends_to_the_phone_and_skips_the_speaker(w: World) -> None:
    presence = Presence(w.state, lambda: w.now, w.log)
    w.desk = NoticeDesk(w.state, lambda: w.now, None, talking=lambda: False, away=presence.away)
    w.hub = ReminderHub(w.store, Speech(), InMemoryCalendar(), w.log, phone=w.phone, desk=w.desk)
    w.hub.attach(w.device)
    await presence.report("away")
    await w.put("brief-1")
    await w.tick()
    assert w.device.got == []
    assert [s[1] for s in w.phone.sent] == ["brief-1"]


def a_question(rid: str, at: datetime = NOW) -> Reminder:
    return Reminder(rid, "Terminou?", at, ReminderKind.REMINDER, ask=True)


@pytest.mark.unit
async def test_a_question_starts_counting_when_the_device_acks(w: World) -> None:
    await w.store.put(a_question("auto-study-1"))
    await w.tick()
    assert w.asked == []
    await w.hub.ack("auto-study-1")
    assert w.asked == ["auto-study-1"]


@pytest.mark.unit
async def test_a_question_starts_counting_only_when_the_phone_took_it(w: World) -> None:
    w.away = True
    w.phone.ok = False
    await w.store.put(a_question("auto-study-1"))
    await w.tick()
    assert w.asked == []
    w.phone.ok = True
    await w.tick(NOW + TEN)
    assert w.asked == ["auto-study-1"]


@pytest.mark.unit
async def test_a_question_is_never_merged_and_goes_last(w: World) -> None:
    w.talking = True
    await w.store.put(a_question("auto-study-1"))
    await w.put("brief-1", "A")
    await w.put("week-1", "B")
    await w.tick()
    w.talking = False
    await w.tick(NOW + TEN)
    assert [i.split("-")[0] for i in w.device.got] == ["held", "auto"]
    assert w.device.said[1] == "Terminou?"


@pytest.mark.unit
async def test_a_failing_question_store_stops_nothing(w: World) -> None:
    w.ask_error = OSError("disk")
    await w.store.put(a_question("auto-study-1"))
    await w.tick()
    await w.hub.ack("auto-study-1")
    assert await w.ids() == []
    assert "notices.desk_failed" in w.log.names()


@pytest.mark.unit
async def test_the_opening_of_held_notices_varies(w: World) -> None:
    w.phrases = Phrases(lambda n: n - 1)
    w.boot()
    w.talking = True
    await w.put("brief-1", "A")
    await w.put("brief-2", "B")
    await w.tick()
    w.talking = False
    await w.tick()
    assert w.device.said == [f"{PHRASES['held'][-1]}: A. B."]
