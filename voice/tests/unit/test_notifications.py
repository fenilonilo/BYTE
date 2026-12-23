from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import numpy as np
import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger
from tests.fakes.voice import FakeSocket, FakeSpeaker
from voice.notifications import BEEPS, CHIME, RING_PAUSE_SECONDS, Notifier
from voice.owner import FEATURES, OwnerGate, OwnerModel

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SPEECH = b"\x01\x00" * 10


class StopError(Exception):
    pass


class Rig:
    def __init__(
        self,
        ring_seconds: float = 300.0,
        card: int | None = 80,
        owner: OwnerGate | None = None,
    ) -> None:
        self.socket = FakeSocket()
        self.speaker = FakeSpeaker()
        self.clock = FakeClock()
        self.log = RecordingLogger()
        self.idle = True
        self.slept: list[float] = []
        self.hook: Callable[[], None] | None = None
        self.notifier = Notifier(
            connect=self._connect,
            speaker=self.speaker,
            log=self.log,
            idle=lambda: self.idle,
            clock=self.clock,
            sleep=self._sleep,
            ring_seconds=ring_seconds,
            mixer=self._mixer,
            owner=owner,
        )
        self.card = card  # None: amixer fails
        self.mixer_calls: list[int | None] = []
        self.connects = 0
        self.fail_first = False

    async def _connect(self) -> FakeSocket:
        self.connects += 1
        if self.fail_first and self.connects == 1:
            raise ConnectionRefusedError
        return self.socket

    async def _mixer(self, level: int | None) -> int | None:
        self.mixer_calls.append(level)
        if self.card is not None and level is not None:
            self.card = level
        return self.card

    async def _sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.clock.advance(seconds)
        if self.hook is not None:
            self.hook()
        await asyncio.sleep(0)

    def send(self, rid: str, kind: str) -> None:
        self.socket.push({"type": "reminder", "id": rid, "kind": kind})
        self.socket.push(SPEECH)

    async def serve(self) -> None:
        self.socket.end()
        await self.notifier._serve(self.socket)  # pyright: ignore[reportPrivateUsage]


def acks(rig: Rig) -> list[object]:
    return [e["id"] for e in rig.socket.events() if e["type"] == "ack"]


@pytest.mark.unit
async def test_reminder_chimes_speaks_once_and_acks() -> None:
    rig = Rig()
    rig.send("r1", "lembrete")
    await rig.serve()
    assert rig.speaker.played == [CHIME + SPEECH]
    assert acks(rig) == ["r1"]


@pytest.mark.unit
async def test_reminder_waits_for_the_live_conversation_to_end() -> None:
    rig = Rig()
    rig.idle = False

    def end_conversation() -> None:
        rig.idle = True

    rig.hook = end_conversation
    rig.send("r1", "lembrete")
    await rig.serve()
    assert rig.slept[0] < 1  # polled while busy
    assert rig.speaker.played == [CHIME + SPEECH]


@pytest.mark.unit
async def test_alarm_rings_until_the_wake_word_stops_it() -> None:
    rig = Rig()

    def wake_on_third_ring() -> None:
        if len(rig.speaker.played) == 3 and rig.notifier.ringing:
            assert rig.notifier.stop()

    rig.hook = wake_on_third_ring
    rig.send("a1", "alarme")
    await rig.serve()
    assert len(rig.speaker.played) == 3
    assert rig.speaker.cleared == 1
    assert acks(rig) == ["a1"]
    assert not rig.notifier.stop()  # nothing playing any more


@pytest.mark.unit
async def test_alarm_nobody_stops_gives_up_after_the_cap() -> None:
    rig = Rig(ring_seconds=RING_PAUSE_SECONDS * 4)
    rig.send("a1", "alarme")
    await rig.serve()
    assert len(rig.speaker.played) == 4
    assert acks(rig) == ["a1"]


@pytest.mark.unit
async def test_alarm_says_its_message_only_every_few_rings() -> None:
    rig = Rig(ring_seconds=RING_PAUSE_SECONDS * 5)
    rig.send("a1", "alarme")
    await rig.serve()
    assert rig.speaker.played == [BEEPS + SPEECH, BEEPS, BEEPS, BEEPS, BEEPS + SPEECH]


@pytest.mark.unit
async def test_stopping_in_the_pause_ends_the_alarm_at_once() -> None:
    rig = Rig()
    start = rig.clock()

    def wake() -> None:
        rig.notifier.stop()

    rig.hook = wake
    rig.send("a1", "alarme")
    await rig.serve()
    assert rig.clock() - start < 1.0  # not a whole pause: the next wake must open a chat
    assert not rig.notifier.ringing


@pytest.mark.unit
async def test_an_alarm_already_stopped_is_not_rung_again_when_its_ack_was_lost() -> None:
    rig = Rig(ring_seconds=RING_PAUSE_SECONDS)
    rig.send("a1", "alarme")
    rig.socket.closed = True  # the link died while it rang
    with pytest.raises(ConnectionError):
        await rig.serve()
    rig.socket = FakeSocket()
    rig.send("a1", "alarme")  # unacked, so the server sends it again
    await rig.serve()
    assert len(rig.speaker.played) == 1
    assert acks(rig) == ["a1"]


@pytest.mark.unit
async def test_wake_word_while_speaking_a_reminder_silences_it() -> None:
    rig = Rig()
    rig.speaker.is_busy = True

    def wake() -> None:
        assert rig.notifier.stop()

    rig.hook = wake
    rig.send("r1", "lembrete")
    await rig.serve()
    assert acks(rig) == ["r1"]


@pytest.mark.unit
async def test_audio_without_a_header_and_other_events_are_ignored() -> None:
    rig = Rig()
    rig.socket.push(SPEECH)
    rig.socket.push({"type": "hello"})
    rig.socket.push(SPEECH)
    await rig.serve()
    assert rig.speaker.played == []
    assert acks(rig) == []


@pytest.mark.unit
async def test_run_reconnects_after_a_failure() -> None:
    rig = Rig()
    rig.fail_first = True

    def stop_after_second_connect() -> None:
        if rig.connects >= 2:
            raise StopError

    rig.hook = stop_after_second_connect
    rig.socket.end()
    with pytest.raises(StopError):
        await rig.notifier.run()
    assert rig.connects == 2
    assert "voice.notify_link_failed" in rig.log.names()
    assert "voice.notify_linked" in rig.log.names()


def volumes(rig: Rig) -> list[object]:
    return [e["level"] for e in rig.socket.events() if e["type"] == "volume"]


@pytest.mark.unit
async def test_link_reports_the_card_volume_and_a_request_sets_it() -> None:
    rig = Rig()
    rig.socket.push({"type": "volume", "level": 95})
    rig.socket.push({"type": "volume", "level": 101})  # out of range: only read back
    rig.socket.push({"type": "volume", "level": True})
    await rig.serve()
    assert rig.mixer_calls == [None, 95, None, None]
    assert volumes(rig) == [80, 95, 95, 95]


@pytest.mark.unit
async def test_a_volume_between_a_reminder_header_and_its_audio_keeps_the_reminder() -> None:
    rig = Rig()
    rig.socket.push({"type": "reminder", "id": "r1", "kind": "lembrete"})
    rig.socket.push({"type": "volume", "level": 60})
    rig.socket.push(SPEECH)
    await rig.serve()
    assert rig.speaker.played == [CHIME + SPEECH]
    assert acks(rig) == ["r1"]


@pytest.mark.unit
async def test_a_failing_mixer_reports_nothing_and_logs() -> None:
    rig = Rig(card=None)
    rig.socket.push({"type": "volume", "level": 50})
    await rig.serve()
    assert volumes(rig) == []
    assert rig.log.names().count("voice.mixer_failed") == 2  # on link and on the request


def owner_reports(rig: Rig) -> list[tuple[object, object]]:
    return [(e["on"], e["ready"]) for e in rig.socket.events() if e["type"] == "owner_only"]


async def test_the_owner_choice_is_reported_on_link_and_after_each_change(tmp_path: Path) -> None:
    ones = np.ones(FEATURES)
    gate = OwnerGate(OwnerModel(ones, 0.0, ones, ones, 0.5), tmp_path / "owner_only.json")
    rig = Rig(owner=gate)
    rig.socket.push({"type": "reminder", "id": "r1", "kind": "lembrete"})
    rig.socket.push({"type": "owner_only", "on": True})
    rig.socket.push({"type": "owner_only", "on": "false"})  # not a boolean: ignored
    rig.socket.push(b"\x01\x00")
    await rig.serve()
    assert owner_reports(rig) == [(False, True), (True, True)]
    assert gate.enabled
    assert {"type": "ack", "id": "r1"} in rig.socket.events()  # the header survived


async def test_without_a_model_the_client_reports_it_is_off_and_not_ready(tmp_path: Path) -> None:
    rig = Rig(owner=OwnerGate(None, tmp_path / "owner_only.json"))
    rig.socket.push({"type": "owner_only", "on": True})
    await rig.serve()
    assert owner_reports(rig) == [(False, False), (False, False)]


def asked(rig: Rig) -> list[str]:
    """Wire a listen callback that records the ack state at the moment it is called."""
    calls: list[str] = []
    rig.notifier._listen = lambda: calls.append(str(acks(rig)))  # pyright: ignore[reportPrivateUsage]
    return calls


def ask(rig: Rig, rid: str = "q1") -> None:
    rig.socket.push({"type": "reminder", "id": rid, "kind": "lembrete", "ask": True})
    rig.socket.push(SPEECH)


@pytest.mark.unit
async def test_a_question_is_acked_and_then_listened_for() -> None:
    rig = Rig()
    calls = asked(rig)
    rig.send("r1", "lembrete")
    ask(rig)
    await rig.serve()
    assert calls == ["['r1', 'q1']"]


@pytest.mark.unit
async def test_a_silenced_question_is_not_listened_for() -> None:
    rig = Rig()
    calls = asked(rig)
    rig.speaker.is_busy = True

    def silence() -> None:
        rig.notifier.stop()

    rig.hook = silence
    ask(rig)
    await rig.serve()
    assert calls == []
    assert acks(rig) == ["q1"]


@pytest.mark.unit
async def test_a_question_sent_again_after_a_lost_ack_is_not_listened_for() -> None:
    rig = Rig()
    calls = asked(rig)
    ask(rig)
    ask(rig)
    await rig.serve()
    assert len(calls) == 1
    assert acks(rig) == ["q1", "q1"]


@pytest.mark.unit
async def test_a_service_that_does_not_listen_just_plays_and_acks() -> None:
    rig = Rig()
    ask(rig)
    await rig.serve()
    assert rig.speaker.played == [CHIME + SPEECH]
    assert acks(rig) == ["q1"]
