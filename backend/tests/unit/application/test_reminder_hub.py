from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.cached_speech import CachedSpeech
from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.application.reminder_hub import MAX_FRAME_BYTES, ReminderHub, ReminderListener
from app.domain.exceptions import SpeechError
from app.domain.reminders import Reminder, ReminderKind
from app.ports.speech import SpeechPort
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


class EchoSpeech(SpeechPort):
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def synthesize(self, text: str) -> bytes:
        if self.fail:
            raise SpeechError("boom")
        return text.encode()


class Device(ReminderListener):
    def __init__(self) -> None:
        self.got: list[tuple[str, ReminderKind, bytes]] = []

    async def push(self, reminder: Reminder, audio: bytes) -> None:
        self.got.append((reminder.id, reminder.kind, audio))


class Harness:
    def __init__(
        self, tmp_path: Path, speech: SpeechPort | None = None, phone: RecordingPush | None = None
    ) -> None:
        self.store = JsonReminderStore(tmp_path / "r.json")
        self.calendar = InMemoryCalendar()
        self.log = RecordingLogger()
        self.hub = ReminderHub(
            self.store,
            speech or EchoSpeech(),
            self.calendar,
            self.log,
            phone=phone,
            push_after=timedelta(seconds=60),
        )

    async def ids(self) -> list[str]:
        return [r.id for r in await self.store.all()]


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def due(rid: str = "r1", at: datetime = NOW, expires: datetime | None = None) -> Reminder:
    return Reminder(rid, "pagar a luz", at, ReminderKind.REMINDER, expires)


@pytest.mark.unit
async def test_due_reminder_is_spoken_on_the_device(h: Harness) -> None:
    device = Device()
    h.hub.attach(device)
    await h.store.put(due())
    await h.store.put(due("later", NOW + MINUTE))
    await h.hub.tick(NOW)
    assert device.got == [("r1", ReminderKind.REMINDER, b"pagar a luz")]


class TimedSpeech(SpeechPort):
    """Audio length follows the text: `rates[n]` bytes per character on the n-th call."""

    def __init__(self, *rates: int, fail_after: int | None = None) -> None:
        self.rates = rates
        self.fail_after = fail_after
        self.texts: list[str] = []

    async def synthesize(self, text: str) -> bytes:
        if len(self.texts) == self.fail_after:
            raise SpeechError("boom")
        rate = self.rates[min(len(self.texts), len(self.rates) - 1)]
        self.texts.append(text)
        return b"\1\2" * (len(text) * rate // 2)


SENTENCE = "Uma frase com algumas palavras para o resumo. "
RATE = 10_000  # 288 characters fill the frame


async def spoken(
    tmp_path: Path, speech: SpeechPort, text: str, kind: ReminderKind = ReminderKind.REMINDER
) -> bytes:
    h = Harness(tmp_path, speech)
    device = Device()
    h.hub.attach(device)
    await h.store.put(Reminder("r1", text, NOW, kind))
    await h.hub.tick(NOW)
    return device.got[0][2]


@pytest.mark.unit
async def test_a_notice_that_fits_is_synthesized_once_untouched(tmp_path: Path) -> None:
    speech = TimedSpeech(RATE)
    text = "Primeira. Segunda sem ponto " + "a" * 260  # exactly the limit
    audio = await spoken(tmp_path, speech, text)
    assert speech.texts == [text]
    assert len(audio) == MAX_FRAME_BYTES


@pytest.mark.unit
@pytest.mark.parametrize("kind", [ReminderKind.REMINDER, ReminderKind.ALARM])
async def test_a_long_notice_is_cut_by_the_length_of_its_audio(
    tmp_path: Path, kind: ReminderKind
) -> None:
    speech = TimedSpeech(RATE)
    text = SENTENCE * 20
    audio = await spoken(tmp_path, speech, text, kind)
    # 288 characters fit, 273 with the margin: five whole sentences
    assert speech.texts == [text, (SENTENCE * 5).rstrip()]
    assert len(audio) <= MAX_FRAME_BYTES


@pytest.mark.unit
async def test_a_notice_still_too_long_is_truncated_after_two_more_tries(tmp_path: Path) -> None:
    speech = TimedSpeech(RATE, RATE * 4, RATE * 16)
    audio = await spoken(tmp_path, speech, SENTENCE * 20)
    assert len(speech.texts) == 3
    assert len(speech.texts[2]) < len(speech.texts[1]) < len(speech.texts[0])
    assert audio == b"\1\2" * (MAX_FRAME_BYTES // 2)


@pytest.mark.unit
async def test_a_failure_while_shortening_still_rings_without_words(tmp_path: Path) -> None:
    assert await spoken(tmp_path, TimedSpeech(RATE, fail_after=1), SENTENCE * 20) == b""


@pytest.mark.unit
async def test_sent_once_per_connection_until_acked(h: Harness) -> None:
    device = Device()
    h.hub.attach(device)
    await h.store.put(due())
    await h.hub.tick(NOW)
    await h.hub.tick(NOW + MINUTE)
    assert len(device.got) == 1
    await h.hub.ack("r1")
    assert await h.ids() == []


@pytest.mark.unit
async def test_unacked_reminder_is_sent_again_on_reconnect(h: Harness) -> None:
    first, second = Device(), Device()
    h.hub.attach(first)
    await h.store.put(due())
    await h.hub.tick(NOW)
    h.hub.detach(first)
    h.hub.attach(second)
    await h.hub.tick(NOW)
    assert [g[0] for g in second.got] == ["r1"]


@pytest.mark.unit
async def test_offline_reminder_waits_and_is_delivered_late(h: Harness) -> None:
    await h.store.put(due())
    await h.hub.tick(NOW)
    assert await h.ids() == ["r1"]
    device = Device()
    h.hub.attach(device)
    await h.hub.tick(NOW + timedelta(hours=3))
    assert [g[0] for g in device.got] == ["r1"]


@pytest.mark.unit
async def test_expired_reminders_are_dropped_unspoken(h: Harness) -> None:
    device = Device()
    h.hub.attach(device)
    await h.store.put(due(expires=NOW))
    await h.hub.tick(NOW)
    assert device.got == []
    assert await h.ids() == []


@pytest.mark.unit
async def test_detach_of_a_replaced_listener_keeps_the_new_one(h: Harness) -> None:
    old, new = Device(), Device()
    h.hub.attach(old)
    h.hub.attach(new)
    h.hub.detach(old)
    await h.store.put(due())
    await h.hub.tick(NOW)
    assert len(new.got) == 1


@pytest.mark.unit
async def test_speech_failure_still_rings_without_words(tmp_path: Path) -> None:
    h = Harness(tmp_path, EchoSpeech(fail=True))
    device = Device()
    h.hub.attach(device)
    await h.store.put(due())
    await h.hub.tick(NOW)
    assert device.got == [("r1", ReminderKind.REMINDER, b"")]
    assert "reminders.speech_failed" in h.log.names()


@pytest.mark.unit
async def test_ack_of_unknown_id_is_ignored(h: Harness) -> None:
    await h.hub.ack("nope")


@pytest.mark.unit
async def test_calendar_event_is_warned_ten_minutes_before(h: Harness) -> None:
    await h.calendar.create_event("k", "dentista", NOW + timedelta(minutes=30), 60)
    await h.hub.sync_calendar(NOW)
    device = Device()
    h.hub.attach(device)
    await h.hub.tick(NOW + timedelta(minutes=19))
    assert device.got == []
    await h.hub.tick(NOW + timedelta(minutes=20))
    assert device.got[0][2] == "dentista, às 12 e 30".encode()


@pytest.mark.unit
async def test_an_acked_calendar_warning_is_not_recreated_by_the_next_sync(h: Harness) -> None:
    await h.calendar.create_event("k", "dentista", NOW + timedelta(minutes=5), 60)
    await h.hub.sync_calendar(NOW)
    (warning,) = await h.ids()
    await h.hub.ack(warning)
    await h.hub.sync_calendar(NOW + MINUTE)
    assert await h.ids() == []


@pytest.mark.unit
async def test_sync_drops_warnings_of_deleted_events_and_keeps_user_reminders(
    h: Harness,
) -> None:
    event = await h.calendar.create_event("k", "dentista", NOW + timedelta(minutes=30), 60)
    await h.store.put(due("mine", NOW + timedelta(hours=1)))
    await h.hub.sync_calendar(NOW)
    assert len(await h.ids()) == 2
    await h.calendar.delete_event(event.id)
    await h.hub.sync_calendar(NOW + MINUTE)
    assert await h.ids() == ["mine"]


@pytest.mark.unit
async def test_sync_reads_tomorrow_too_and_skips_started_events(h: Harness) -> None:
    late = datetime(2026, 10, 21, 23, 55, tzinfo=UTC)
    await h.calendar.create_event("a", "virada", late + timedelta(minutes=10), 30)
    await h.calendar.create_event("b", "passou", late - timedelta(hours=1), 30)
    await h.hub.sync_calendar(late)
    (only,) = await h.store.all()
    assert only.text.startswith("virada")


DELAY = timedelta(seconds=60)


@pytest.mark.unit
async def test_acked_reminder_never_reaches_the_phone(tmp_path: Path) -> None:
    phone = RecordingPush()
    h = Harness(tmp_path, phone=phone)
    h.hub.attach(Device())
    await h.store.put(due())
    await h.hub.tick(NOW)
    await h.hub.ack("r1")
    await h.hub.tick(NOW + DELAY)
    assert phone.sent == []


@pytest.mark.unit
async def test_a_reminder_the_device_is_still_playing_stays_off_the_phone(
    tmp_path: Path,
) -> None:
    phone = RecordingPush()
    h = Harness(tmp_path, phone=phone)
    h.hub.attach(Device())
    await h.store.put(due())
    await h.hub.tick(NOW)
    await h.hub.tick(NOW + DELAY * 5)  # an alarm rings until the owner stops it
    assert phone.sent == []
    assert await h.ids() == ["r1"]


@pytest.mark.unit
async def test_unacked_reminder_of_a_device_that_left_goes_to_the_phone_once(
    tmp_path: Path,
) -> None:
    phone = RecordingPush()
    h = Harness(tmp_path, phone=phone)
    device = Device()
    h.hub.attach(device)
    await h.store.put(due())
    await h.hub.tick(NOW)
    h.hub.detach(device)
    await h.hub.tick(NOW + DELAY - timedelta(seconds=1))
    assert phone.sent == []
    await h.hub.tick(NOW + DELAY)
    await h.hub.tick(NOW + DELAY * 2)
    assert phone.sent == [("Byte", "pagar a luz", "default")]
    assert phone.links == ["agenda"]
    assert await h.ids() == []


@pytest.mark.unit
async def test_offline_alarm_goes_urgent_to_the_phone(tmp_path: Path) -> None:
    phone = RecordingPush()
    h = Harness(tmp_path, phone=phone)
    await h.store.put(Reminder("a1", "acordar", NOW, ReminderKind.ALARM))
    await h.hub.tick(NOW)
    assert phone.sent == []
    await h.hub.tick(NOW + DELAY)
    assert phone.sent == [("Byte", "acordar", "urgent")]


@pytest.mark.unit
async def test_failed_push_keeps_the_reminder_and_retries_later(tmp_path: Path) -> None:
    phone = RecordingPush(ok=False)
    h = Harness(tmp_path, phone=phone)
    await h.store.put(due())
    await h.hub.tick(NOW + DELAY)
    await h.hub.tick(NOW + DELAY + timedelta(seconds=5))
    assert len(phone.sent) == 1
    assert await h.ids() == ["r1"]
    assert "reminders.push_failed" in h.log.names()
    phone.ok = True
    await h.hub.tick(NOW + DELAY * 2)
    assert len(phone.sent) == 2
    assert await h.ids() == []
    device = Device()
    h.hub.attach(device)
    await h.hub.tick(NOW + DELAY * 2)
    assert device.got == []


@pytest.mark.unit
async def test_pushed_calendar_warning_is_not_recreated(tmp_path: Path) -> None:
    phone = RecordingPush()
    h = Harness(tmp_path, phone=phone)
    await h.calendar.create_event("a", "dentista", NOW + timedelta(minutes=30), 30)
    at = NOW + timedelta(minutes=20)
    await h.hub.sync_calendar(at)
    await h.hub.tick(at + DELAY)
    await h.hub.sync_calendar(at + DELAY)
    await h.hub.tick(at + DELAY * 2)
    assert len(phone.sent) == 1


@pytest.mark.unit
async def test_reminder_without_phone_fallback_waits_for_the_device(tmp_path: Path) -> None:
    phone = RecordingPush()
    h = Harness(tmp_path, phone=phone)
    await h.store.put(
        Reminder("d1", "documento pronto", NOW, ReminderKind.REMINDER, phone_fallback=False)
    )
    await h.hub.tick(NOW + DELAY)
    await h.hub.tick(NOW + DELAY * 3)
    assert phone.sent == []
    assert await h.ids() == ["d1"]
    device = Device()
    h.hub.attach(device)
    await h.hub.tick(NOW + DELAY * 3)
    assert [g[0] for g in device.got] == ["d1"]


class HangingSpeech(SpeechPort):
    async def synthesize(self, text: str) -> bytes:
        await asyncio.Event().wait()
        return b""


class Heard(Device):
    def __init__(self) -> None:
        super().__init__()
        self.first = asyncio.Event()

    async def push(self, reminder: Reminder, audio: bytes) -> None:
        await super().push(reminder, audio)
        self.first.set()


@pytest.mark.unit
async def test_an_alarm_goes_out_before_a_slow_reminder_with_its_own_voice(tmp_path: Path) -> None:
    store = JsonReminderStore(tmp_path / "r.json")
    hub = ReminderHub(
        store, HangingSpeech(), InMemoryCalendar(), RecordingLogger(), alarm_speech=EchoSpeech()
    )
    device = Heard()
    hub.attach(device)
    await store.put(due("first", NOW - MINUTE))
    await store.put(Reminder("wake", "acorda", NOW, ReminderKind.ALARM, None))
    tick = asyncio.create_task(hub.tick(NOW))
    try:
        await asyncio.wait_for(device.first.wait(), 2)
    finally:
        tick.cancel()
    assert device.got == [("wake", ReminderKind.ALARM, b"acorda")]


class CountedHang(HangingSpeech):
    calls = 0

    async def synthesize(self, text: str) -> bytes:
        self.calls += 1
        return await super().synthesize(text)


@pytest.mark.unit
async def test_one_slow_network_voice_costs_the_tick_a_single_timeout(tmp_path: Path) -> None:
    primary, log = CountedHang(), RecordingLogger()
    speech = CachedSpeech(
        primary,
        EchoSpeech(),
        tmp_path / "speech",
        voice="v",
        model="m",
        log=log,
        clock=lambda: NOW,
        timeout=0.05,
    )
    store = JsonReminderStore(tmp_path / "r.json")
    hub = ReminderHub(store, speech, InMemoryCalendar(), log)
    device = Device()
    hub.attach(device)
    for rid in ("a", "b", "c"):
        await store.put(due(rid))
    await asyncio.wait_for(hub.tick(NOW), 2)
    assert [audio for _, _, audio in device.got] == [b"pagar a luz"] * 3
    assert primary.calls == 1
