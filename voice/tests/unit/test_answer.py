"""Byte asked something: the answer is taken for a few seconds without the wake word."""

from __future__ import annotations

import asyncio

import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger
from tests.fakes.voice import FakeDetector, FakeGauge, FakeSocket, FakeSpeaker
from tests.unit.test_session import FRAME, Rig, event, heard, mic, middle, settle, tone
from voice.notifications import CHIME, WAKE_CHIME, Notifier
from voice.session import SessionConfig, VoiceSession

SPEECH = b"\x01\x00" * 10
# as the daemon runs: every guard that the window could trip over is on
CONFIG = SessionConfig(no_speech_seconds=6.0, preroll_seconds=1.0, cooldown_seconds=2.0)


def asking(gauge: FakeGauge | None = None) -> Rig:
    rig = Rig(CONFIG, gauge=gauge or FakeGauge())
    rig.session.listen()
    return rig


async def pass_tail(rig: Rig) -> None:
    rig.clock.advance(0.31)


async def test_the_question_waits_six_seconds_and_then_gives_up() -> None:
    rig = asking()
    assert rig.session.state == "asking"
    rig.clock.advance(6.2)
    await mic(rig, 0.0, 100)
    assert rig.session.state == "asking"
    rig.clock.advance(0.2)
    await mic(rig, 0.0, 100)
    assert rig.session.state == "idle"
    assert rig.log.names() == ["voice.question_unanswered"]
    assert rig.sockets == []
    assert rig.speaker.played == []
    await rig.wake()  # no cooldown after it
    assert rig.session.state == "connecting"


async def test_the_answer_is_sent_with_its_lead_in_and_without_chime_or_wake_clip() -> None:
    rig = asking()
    await mic(rig, 0.9, 900, 900)  # the echo tail: not judged, not kept
    await pass_tail(rig)
    await mic(rig, 0.0, 100, 200, 300)
    await mic(rig, 0.6, 400, 500)
    assert rig.session.state == "connecting"
    await settle()
    await mic(rig, 0.0, 600)
    rig.socket.push({"type": "ready"})
    await settle()
    assert heard(rig) == [200, 300, 400, 500, 600]
    assert rig.speaker.played == []
    assert rig.clips == []
    assert "voice.wake" not in rig.log.names()


async def test_one_soft_frame_at_a_time_is_not_an_answer() -> None:
    rig = asking()
    await pass_tail(rig)
    for score in (0.6, 0.0, 0.6, 0.4, 0.6):
        await mic(rig, score, 100)
    assert rig.session.state == "asking"
    assert rig.sockets == []


async def test_a_silent_server_after_the_answer_closes_on_the_no_speech_time() -> None:
    rig = asking()
    await pass_tail(rig)
    await mic(rig, 0.6, 100, 200)
    await settle()
    rig.socket.push({"type": "ready"})
    await settle()
    rig.clock.advance(5.9)
    await mic(rig, 0.0, 100)
    assert rig.session.state == "live"
    await mic(rig, 0.6, 100, 100)  # a later short word must not restart the count
    rig.clock.advance(0.2)
    await mic(rig, 0.0, 100)
    await settle()
    assert rig.session.state == "idle"
    assert event(rig, "voice.session_end")["reason"] == "no_speech"


async def test_the_wake_word_works_as_always_during_the_window() -> None:
    rig = asking()
    await rig.wake()  # inside the echo tail
    assert rig.session.state == "connecting"
    assert rig.speaker.played == [WAKE_CHIME]
    assert [kind for _, _, kind in rig.clips] == ["wake"]


async def test_a_gauge_that_fails_in_the_window_sends_nothing() -> None:
    gauge = FakeGauge()
    rig = asking(gauge)
    await pass_tail(rig)
    gauge.error = RuntimeError("vad")
    await mic(rig, 0.0, 100)
    assert rig.session.state == "idle"
    assert rig.sockets == []


async def test_without_a_working_gauge_the_question_is_only_spoken() -> None:
    rig = Rig(CONFIG)
    rig.session.listen()
    assert rig.session.state == "idle"


async def test_with_the_owner_filter_on_there_is_no_window() -> None:
    rig = Rig(CONFIG, gauge=FakeGauge())
    rig.filtering = True
    rig.session.listen()
    assert rig.session.state == "idle"


async def test_a_conversation_is_not_interrupted_by_a_window() -> None:
    rig = Rig(CONFIG, gauge=FakeGauge())
    await rig.go_live()
    rig.session.listen()
    assert rig.session.state == "live"


async def test_silence_after_an_earlier_conversation_opens_nothing() -> None:
    rig = Rig(CONFIG, gauge=FakeGauge())
    await rig.go_live_with(1.0)
    await mic(rig, 0.9, 100, 100, 100)
    rig.socket.push({"type": "closed", "reason": "idle"})
    await settle()
    rig.session.listen()
    await pass_tail(rig)
    await mic(rig, 0.0, 100, 100)
    assert rig.session.state == "asking"
    assert len(rig.sockets) == 1


class Daemon:
    """The real session and the real notifier, wired as `voice.main` does."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.log = RecordingLogger()
        self.speaker = FakeSpeaker()
        self.detector = FakeDetector()
        self.gauge = FakeGauge()
        self.notify = FakeSocket()
        self.live: list[FakeSocket] = []
        self.clips: list[str] = []
        self.session = VoiceSession(
            detector=self.detector,
            connect=self._connect_live,
            speaker=self.speaker,
            clock=self.clock,
            log=self.log,
            config=CONFIG,
            save_clip=self._save_clip,
            speech=self.gauge,
        )
        self.notifier = Notifier(
            connect=self._connect_notify,
            speaker=self.speaker,
            log=self.log,
            idle=lambda: self.session.state == "idle",
            clock=self.clock,
            sleep=self._sleep,
            listen=self.session.listen,
        )

    async def _connect_live(self) -> FakeSocket:
        self.live.append(FakeSocket())
        return self.live[-1]

    async def _connect_notify(self) -> FakeSocket:
        return self.notify

    def _save_clip(self, _pcm: bytes, _score: float, kind: str) -> str:
        self.clips.append(kind)
        return "clip.wav"

    async def _sleep(self, seconds: float) -> None:
        self.clock.advance(seconds)
        self.speaker.is_busy = False
        await asyncio.sleep(0)

    def ask(self, rid: str) -> None:
        self.speaker.is_busy = True
        self.notify.push({"type": "reminder", "id": rid, "kind": "lembrete", "ask": True})
        self.notify.push(SPEECH)

    async def frame(self, score: float, value: int) -> None:
        self.gauge.default = score
        await self.session.on_frame(tone(value))


async def test_question_played_acked_answered_and_heard() -> None:
    d = Daemon()
    d.ask("auto-study-1")
    d.notify.push({"type": "reminder", "id": "next", "kind": "lembrete"})
    d.notify.push(SPEECH)
    link = asyncio.create_task(d.notifier.run())
    await settle()
    assert d.speaker.played == [CHIME + SPEECH]  # the next notice waits for the window
    assert d.notify.events() == [{"type": "ack", "id": "auto-study-1"}]
    assert d.session.state == "asking"

    d.clock.advance(0.31)
    await d.frame(0.0, 100)
    await d.frame(0.6, 200)
    await d.frame(0.6, 300)
    await settle()
    await d.frame(0.0, 400)
    d.live[0].push({"type": "ready"})
    await settle()
    await d.frame(0.0, 500)
    sent = [middle(c) for c in d.live[0].audio()]
    assert sent == pytest.approx([100, 200, 300, 400, 500], rel=0.05)
    assert d.speaker.played == [CHIME + SPEECH]  # no wake chime

    d.live[0].push(b"\x00\x00")  # Byte answers: the turn is recorded
    d.live[0].push({"type": "closed", "reason": "idle"})
    for _ in range(20):
        await asyncio.sleep(0.005)
    assert d.clips == ["command"]  # never a wake clip: there is no "Ei Byte" in it
    assert d.speaker.played[-1] == CHIME + SPEECH  # then the notice that waited
    link.cancel()


async def test_unanswered_the_next_notice_goes_out_after_the_window() -> None:
    d = Daemon()
    d.ask("auto-study-1")
    d.notify.push({"type": "reminder", "id": "next", "kind": "lembrete"})
    d.notify.push(SPEECH)
    link = asyncio.create_task(d.notifier.run())
    await settle()
    d.clock.advance(6.5)
    await d.session.on_frame(FRAME)
    await settle()
    assert len(d.speaker.played) == 2
    assert d.live == []
    link.cancel()


async def test_a_gauge_that_cannot_reset_opens_nothing() -> None:
    class Stuck(FakeGauge):
        def reset(self) -> None:
            raise RuntimeError("vad")

    rig = asking(Stuck(default=0.9))
    await pass_tail(rig)
    await mic(rig, 0.9, 100)
    assert rig.session.state == "idle"
    assert rig.sockets == []
