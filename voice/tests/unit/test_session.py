from __future__ import annotations

import asyncio
import threading
from dataclasses import replace
from types import SimpleNamespace
from typing import TYPE_CHECKING

import numpy as np
import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.logger import RecordingLogger
from tests.fakes.voice import FakeDetector, FakeGauge, FakeSocket, FakeSpeaker
from voice.notifications import WAKE_CHIME
from voice.session import SessionConfig, VoiceSession, upsample_16k_to_24k

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

FRAME = np.zeros(1280, dtype=np.int16).tobytes()  # 80 ms at 16 kHz


def tone(value: int) -> bytes:
    return np.full(1280, value, dtype=np.int16).tobytes()


def middle(chunk: bytes) -> int:
    return int(np.frombuffer(chunk, dtype=np.int16)[len(chunk) // 4])


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


class Rig:
    def __init__(
        self,
        config: SessionConfig | None = None,
        connect_error: Exception | None = None,
        gauge: FakeGauge | None = None,
    ) -> None:
        self.gauge = gauge
        self.clips: list[tuple[bytes, float, str]] = []
        self.sockets: list[FakeSocket] = []
        self.connect_error = connect_error
        self.clip_error: Exception | None = None
        self.clip_gate: threading.Event | None = None
        self.detector = FakeDetector()
        self.speaker = FakeSpeaker()
        self.clock = FakeClock()
        self.log = RecordingLogger()
        self.is_owner: Callable[[], bool] = lambda: True
        self.session = VoiceSession(
            detector=self.detector,
            connect=self._connect,
            speaker=self.speaker,
            clock=self.clock,
            log=self.log,
            config=config or SessionConfig(),
            ringing=lambda: self.ringing,
            interrupt=lambda: self.ringing,
            save_clip=self._save_clip,
            speech=gauge,
            is_owner=lambda: self.is_owner(),  # noqa: PLW0108 - tests swap it
            owner_filtering=lambda: self.filtering,
        )
        self.ringing = False
        self.filtering = False

    def _save_clip(self, pcm: bytes, score: float, kind: str) -> str:
        if self.clip_gate is not None and kind == "command":
            self.clip_gate.wait(timeout=5)
        if self.clip_error is not None:
            raise self.clip_error
        self.clips.append((pcm, score, kind))
        return f"clip{len(self.clips)}.wav"

    async def _connect(self) -> FakeSocket:
        if self.connect_error is not None:
            raise self.connect_error
        self.sockets.append(FakeSocket())
        return self.sockets[-1]

    @property
    def socket(self) -> FakeSocket:
        return self.sockets[-1]

    async def wake(self) -> None:
        self.detector.wake_next = True
        await self.session.on_frame(FRAME)
        await settle()

    async def go_live(self) -> None:
        await self.wake()
        self.socket.push({"type": "ready"})
        await settle()

    async def go_live_with(self, *scores: float) -> None:
        await feed(self, *scores)
        self.socket.push({"type": "ready"})
        await settle()


def test_upsample_ratio_is_three_to_two() -> None:
    assert len(upsample_16k_to_24k(FRAME)) == 3840


async def test_idle_frames_only_reach_the_detector() -> None:
    rig = Rig()
    await rig.session.on_frame(FRAME)
    assert rig.detector.calls == 1
    assert rig.sockets == []
    assert rig.session.state == "idle"


async def test_wake_opens_the_socket_and_sends_start() -> None:
    rig = Rig(SessionConfig(segment="home"))
    await rig.wake()
    assert rig.session.state == "connecting"
    assert rig.socket.events() == [{"type": "start", "segment": "home"}]


async def test_audio_before_ready_is_buffered_then_flushed_in_order() -> None:
    rig = Rig()
    await rig.wake()
    for value in (100, 200, 300):
        await rig.session.on_frame(tone(value))
    assert rig.socket.audio() == []
    rig.socket.push({"type": "ready"})
    await settle()
    assert rig.session.state == "live"
    assert [middle(c) for c in rig.socket.audio()] == pytest.approx([100, 200, 300], rel=0.05)


async def test_buffer_keeps_only_the_latest_frames() -> None:
    rig = Rig(SessionConfig(buffer_seconds=0.16))  # two frames
    await rig.wake()
    for value in (100, 200, 300, 400):
        await rig.session.on_frame(tone(value))
    rig.socket.push({"type": "ready"})
    await settle()
    assert [middle(c) for c in rig.socket.audio()] == pytest.approx([300, 400], rel=0.05)


async def test_wake_plays_a_chime() -> None:
    rig = Rig()
    await rig.wake()
    assert rig.speaker.played == [WAKE_CHIME]


async def test_the_chime_never_reaches_the_model() -> None:
    rig = Rig(SessionConfig(echo_tail_seconds=0.3))
    await rig.wake()
    rig.speaker.is_busy = True
    await rig.session.on_frame(tone(100))  # the mic hears the chime
    rig.speaker.is_busy = False
    await rig.session.on_frame(tone(200))  # its echo tail
    rig.clock.advance(0.31)
    await rig.session.on_frame(tone(300))  # the owner
    rig.socket.push({"type": "ready"})
    await settle()
    assert [middle(c) for c in rig.socket.audio()] == pytest.approx([300], rel=0.05)


async def test_second_wake_while_connecting_is_ignored() -> None:
    rig = Rig()
    await rig.wake()
    rig.detector.wake_next = True
    await rig.session.on_frame(FRAME)
    await settle()
    assert len(rig.sockets) == 1
    assert rig.detector.calls == 1


async def test_binary_before_ready_is_not_played() -> None:
    rig = Rig()
    await rig.wake()
    rig.socket.push(b"\x01\x02")
    await settle()
    assert rig.speaker.played == [WAKE_CHIME]


async def test_live_frames_are_upsampled_and_sent() -> None:
    rig = Rig()
    await rig.go_live()
    await rig.session.on_frame(FRAME)
    assert [len(c) for c in rig.socket.audio()] == [3840]


async def test_odd_length_frame_is_dropped_without_crashing() -> None:
    rig = Rig()
    await rig.go_live()
    await rig.session.on_frame(b"\x00\x00\x00")
    assert rig.socket.audio() == []
    assert rig.session.state == "live"


async def test_server_audio_is_played() -> None:
    rig = Rig()
    await rig.go_live()
    rig.socket.push(b"\x01\x00" * 10)
    await settle()
    assert rig.speaker.played == [WAKE_CHIME, b"\x01\x00" * 10]


async def test_mic_is_muted_while_speaking_and_for_the_echo_tail() -> None:
    rig = Rig()
    await rig.go_live()
    await arm(rig)
    rig.speaker.is_busy = True
    await rig.session.on_frame(FRAME)
    assert rig.socket.audio() == []
    rig.speaker.is_busy = False
    rig.clock.advance(0.1)
    await rig.session.on_frame(FRAME)  # inside the 0.3 s tail
    assert rig.socket.audio() == []
    rig.clock.advance(0.3)
    await rig.session.on_frame(FRAME)
    assert len(rig.socket.audio()) == 1


async def test_wake_word_over_byte_cuts_it_off_and_opens_the_mic() -> None:
    rig = Rig(SessionConfig(echo_tail_seconds=0.3))
    await rig.go_live()
    rig.speaker.is_busy = True  # Byte is talking: plain speech is ignored as echo
    await rig.session.on_frame(FRAME)
    assert rig.socket.audio() == []
    rig.detector.wake_next = True
    await rig.session.on_frame(FRAME)  # "Ei Byte" over its voice
    assert rig.speaker.cleared == 1
    assert {"type": "played", "audio_end_ms": 1234} in rig.socket.events()
    assert rig.speaker.played[-1] == WAKE_CHIME
    rig.speaker.is_busy = False
    rig.socket.push(b"\x01\x00" * 10)  # the rest of the cut answer still streams in
    await settle()
    assert rig.speaker.played[-1] == WAKE_CHIME
    rig.clock.advance(0.4)
    await rig.session.on_frame(FRAME)  # the owner's new request reaches the server
    assert len(rig.socket.audio()) == 1
    rig.socket.push({"type": "interrupt"})
    rig.socket.push(b"\x02\x00")  # the next answer plays again
    await settle()
    assert rig.speaker.played[-1] == b"\x02\x00"


async def test_interrupt_flushes_playback_and_reports_played_ms() -> None:
    rig = Rig()
    await rig.go_live()
    rig.speaker.played_ms = 1234
    rig.socket.push({"type": "interrupt"})
    await settle()
    assert rig.speaker.cleared == 1
    assert {"type": "played", "audio_end_ms": 1234} in rig.socket.events()


async def arm(rig: Rig) -> None:
    rig.socket.push({"type": "turn_done"})
    await settle()


async def test_idle_timeout_closes_the_link() -> None:
    rig = Rig()
    await rig.go_live()
    await arm(rig)
    rig.clock.advance(9)
    await rig.session.on_frame(FRAME)
    await settle()
    assert rig.socket.closed
    assert rig.session.state == "idle"
    assert "voice.idle_close" in rig.log.names()
    assert rig.detector.resets == 1
    assert rig.speaker.cleared >= 1


async def test_no_idle_close_before_the_first_turn_done() -> None:
    rig = Rig()
    await rig.go_live()
    rig.clock.advance(20)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed


async def test_server_events_count_as_activity() -> None:
    rig = Rig()
    await rig.go_live()
    await arm(rig)
    rig.clock.advance(7)
    rig.socket.push({"type": "transcript", "role": "assistant", "text": "ignored", "final": True})
    await settle()
    rig.clock.advance(7)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed


async def test_agent_audio_disarms_idle() -> None:
    rig = Rig()
    await rig.go_live()
    await arm(rig)
    rig.socket.push(b"\x01\x01")
    await settle()
    rig.clock.advance(20)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed


async def test_user_transcript_disarms_idle() -> None:
    rig = Rig()
    await rig.go_live()
    await arm(rig)
    rig.socket.push({"type": "transcript", "role": "user", "text": "x", "final": False})
    await settle()
    rig.clock.advance(20)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed


async def test_idle_close_fires_once() -> None:
    rig = Rig()
    await rig.go_live()
    await arm(rig)
    rig.clock.advance(9)
    await rig.session.on_frame(FRAME)
    await rig.session.on_frame(FRAME)
    assert rig.log.names().count("voice.idle_close") == 1


async def test_long_agent_speech_is_not_idle_closed() -> None:
    rig = Rig()
    await rig.go_live()
    rig.speaker.is_busy = True
    for _ in range(300):  # 24 s of agent audio, longer than idle_seconds
        rig.clock.advance(0.08)
        await rig.session.on_frame(FRAME)
    rig.speaker.is_busy = False
    rig.clock.advance(0.31)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed
    assert len(rig.socket.audio()) == 1


async def test_server_close_returns_to_idle_and_resets_the_detector() -> None:
    rig = Rig()
    await rig.go_live()
    rig.socket.end()
    await settle()
    assert rig.session.state == "idle"
    assert rig.detector.resets == 1
    assert rig.speaker.cleared >= 1
    await rig.wake()  # a new wake word opens a fresh session
    assert len(rig.sockets) == 2


async def test_error_event_ends_the_session_and_logs_only_the_code() -> None:
    rig = Rig()
    await rig.go_live()
    rig.socket.push({"type": "error", "code": "session_limit"})
    await settle()
    assert rig.socket.closed
    assert rig.session.state == "idle"
    assert ("warning", "voice.server_error", {"code": "session_limit"}) in rig.log.events


async def test_closed_event_ends_the_session() -> None:
    rig = Rig()
    await rig.go_live()
    rig.socket.push({"type": "closed", "reason": "idle"})
    await settle()
    assert rig.session.state == "idle"


async def test_malformed_server_message_ends_the_session() -> None:
    rig = Rig()
    await rig.wake()
    rig.socket.push("not json")
    await settle()
    assert rig.session.state == "idle"
    assert rig.socket.closed


async def test_connect_failure_returns_to_idle_and_can_retry() -> None:
    rig = Rig(connect_error=OSError("refused"))
    await rig.wake()
    assert rig.session.state == "idle"
    assert ("warning", "voice.link_failed", {"error": "OSError"}) in rig.log.events
    rig.connect_error = None
    await rig.wake()
    assert len(rig.sockets) == 1


class _StatusError(Exception):
    def __init__(self) -> None:
        super().__init__("rejected")
        self.response = SimpleNamespace(status_code=403)


async def test_connect_failure_logs_the_http_status() -> None:
    rig = Rig(connect_error=_StatusError())
    await rig.wake()
    assert ("warning", "voice.link_failed", {"error": "_StatusError", "status": 403}) in (
        rig.log.events
    )


async def test_send_failure_on_a_dead_socket_does_not_crash_the_mic_loop() -> None:
    rig = Rig()
    await rig.go_live()
    rig.socket.closed = True  # peer vanished, receive loop has not noticed yet
    await rig.session.on_frame(FRAME)  # must not raise
    assert rig.socket.audio() == []


async def test_detector_is_not_called_while_live() -> None:
    rig = Rig()
    await rig.go_live()
    calls = rig.detector.calls
    await rig.session.on_frame(FRAME)
    assert rig.detector.calls == calls


async def test_run_closes_the_link_when_the_mic_ends() -> None:
    rig = Rig()
    rig.detector.wake_next = True

    async def mic() -> AsyncIterator[bytes]:
        yield FRAME
        await settle()

    await rig.session.run(mic())
    assert rig.socket.closed
    assert rig.session.state == "idle"


async def test_wake_word_while_an_alarm_rings_only_stops_it() -> None:
    rig = Rig()
    rig.ringing = True
    await rig.wake()
    assert rig.session.state == "idle"
    assert rig.sockets == []
    assert rig.detector.resets == 1


async def test_one_frame_is_enough_to_stop_an_alarm() -> None:
    rig = Rig(SessionConfig(threshold=0.5, patience=3))
    rig.ringing = True
    await feed(rig, 0.9)
    assert rig.detector.resets == 1
    assert rig.sockets == []


async def test_a_session_just_ended_does_not_make_a_ringing_alarm_deaf() -> None:
    rig = Rig(SessionConfig(cooldown_seconds=2.0))
    await rig.go_live()
    rig.socket.end()
    await settle()
    resets = rig.detector.resets
    rig.ringing = True
    await rig.wake()
    assert rig.detector.resets == resets + 1
    assert len(rig.sockets) == 1


# ---------------------------------------------------------------- false-wake guards and logs


def event(rig: Rig, name: str) -> dict[str, object]:
    return next(f for _, n, f in rig.log.events if n == name)


async def feed(rig: Rig, *scores: float, frame: bytes = FRAME) -> None:
    rig.detector.scores = list(scores)
    for _ in scores:
        await rig.session.on_frame(frame)
    await settle()


async def test_patience_needs_consecutive_frames_over_the_threshold() -> None:
    rig = Rig(SessionConfig(threshold=0.5, patience=3))
    await feed(rig, 0.9, 0.8, 0.1)
    assert rig.session.state == "idle"
    assert ("info", "voice.wake_rejected", {"frames": 2, "score": 0.9}) in rig.log.events
    await feed(rig, 0.6, 0.95, 0.7)
    assert rig.session.state == "connecting"
    wake = event(rig, "voice.wake")
    assert wake["score"] == 0.95
    assert wake["frames"] == 3


async def test_a_score_at_the_threshold_does_not_count() -> None:
    rig = Rig(SessionConfig(threshold=0.5, patience=1))
    await feed(rig, 0.5)
    assert rig.session.state == "idle"


async def test_cooldown_after_a_session_ignores_the_wake_word() -> None:
    rig = Rig(SessionConfig(cooldown_seconds=2.0))
    await rig.go_live()
    rig.socket.end()
    await settle()
    await feed(rig, 1.0)
    assert rig.session.state == "idle"
    rig.clock.advance(2.1)
    await feed(rig, 1.0)
    assert rig.session.state == "connecting"


async def test_the_detector_keeps_hearing_during_the_cooldown() -> None:
    rig = Rig(SessionConfig(cooldown_seconds=2.0))
    await rig.go_live()
    rig.socket.end()
    await settle()
    calls = rig.detector.calls
    await feed(rig, 0.0, 0.0)
    assert rig.detector.calls == calls + 2  # its feature window must stay continuous


async def test_silence_after_the_wake_closes_the_session_as_no_speech() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge())
    await rig.go_live()
    rig.clock.advance(5)
    await rig.session.on_frame(tone(100))
    assert not rig.socket.closed
    rig.clock.advance(1.1)
    await rig.session.on_frame(tone(100))
    await settle()
    assert rig.socket.closed
    end = event(rig, "voice.session_end")
    assert end["reason"] == "no_speech"
    assert end["heard_speech"] is False
    assert end["peak_rms"] == 100


async def test_speech_on_the_mic_keeps_the_session_open() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge([1.0, 1.0, 1.0]))
    await rig.go_live()
    for _ in range(3):
        await rig.session.on_frame(FRAME)
    rig.clock.advance(10)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed


async def test_a_user_transcript_counts_as_speech() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge())
    await rig.go_live()
    rig.socket.push({"type": "transcript", "role": "user", "text": "x", "final": True})
    await settle()
    rig.clock.advance(10)
    await rig.session.on_frame(FRAME)
    await settle()
    assert not rig.socket.closed


async def test_wake_saves_the_preroll_clip_and_logs_its_name() -> None:
    rig = Rig(SessionConfig(preroll_seconds=0.16))  # two frames
    await feed(rig, 0.0, frame=tone(1))
    await feed(rig, 0.0, frame=tone(2))
    await feed(rig, 0.7, frame=tone(3))
    assert rig.clips == [(tone(2) + tone(3), 0.7, "wake")]
    assert event(rig, "voice.wake")["clip"] == "clip1.wav"


async def test_no_preroll_means_no_clip() -> None:
    rig = Rig()
    await rig.wake()
    assert rig.clips == []
    assert "clip" not in event(rig, "voice.wake")


async def test_session_end_summarises_the_session() -> None:
    rig = Rig()
    await rig.go_live()
    rig.socket.push({"type": "transcript", "role": "user", "text": "x", "final": True})
    rig.socket.push(bytes(48_000))  # one second of agent audio at 24 kHz
    rig.clock.advance(3)
    rig.socket.push({"type": "closed", "reason": "idle"})
    await settle()
    end = event(rig, "voice.session_end")
    assert end == {
        "reason": "server_idle",
        "seconds": 3.0,
        "user_turns": 1,
        "agent_seconds": 1.0,
        "heard_speech": True,
        "peak_rms": 0,
    }


# ---------------------------------------------------------------- local speech gauge


async def stream(rig: Rig, seconds: float, score: float, frame: bytes = FRAME) -> None:
    """Feed live frames in real time while the gauge gives `score`."""
    assert rig.gauge is not None
    rig.gauge.default = score
    for _ in range(round(seconds / 0.08)):
        rig.clock.advance(0.08)
        await rig.session.on_frame(frame)
    await settle()


def speaking(rig: Rig) -> int:
    return rig.socket.events().count({"type": "speaking"})


async def answered(config: SessionConfig | None = None) -> Rig:
    """A live session past its first answer, so the idle clock is running."""
    rig = Rig(config, gauge=FakeGauge())
    await rig.go_live()
    await arm(rig)
    return rig


async def test_talking_past_the_idle_time_keeps_the_session_open() -> None:
    rig = await answered()
    await stream(rig, 12, 0.9)
    assert rig.session.state == "live"
    await stream(rig, 8.1, 0.0)
    assert rig.session.state == "idle"
    assert event(rig, "voice.session_end")["reason"] == "idle_close"


async def test_a_pause_shorter_than_the_idle_time_keeps_streaming() -> None:
    rig = await answered()
    await stream(rig, 4, 0.9)
    await stream(rig, 3, 0.0)
    await stream(rig, 4, 0.9)
    assert rig.session.state == "live"
    assert len(rig.socket.audio()) == 50 + 38 + 50


async def test_room_noise_closes_an_unanswered_wake() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge())
    await rig.go_live()
    await stream(rig, 5.9, 0.1, frame=tone(900))
    assert rig.session.state == "live"
    await stream(rig, 0.4, 0.1, frame=tone(900))
    end = event(rig, "voice.session_end")
    assert end["reason"] == "no_speech"
    assert end["peak_rms"] == 900


async def test_two_speech_frames_are_a_click_not_speech() -> None:
    rig = Rig(gauge=FakeGauge([0.9, 0.9, 0.0, 0.9, 0.9]))
    await rig.go_live()
    await stream(rig, 0.4, 0.0)
    rig.socket.end()
    await settle()
    assert event(rig, "voice.session_end")["heard_speech"] is False


async def test_speech_while_connecting_counts_as_heard() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge(default=0.9))
    await rig.wake()
    for _ in range(3):
        await rig.session.on_frame(FRAME)
    rig.socket.push({"type": "ready"})
    await settle()
    await stream(rig, 7, 0.0)
    assert rig.session.state == "live"


async def test_endless_speech_without_an_answer_stops_extending() -> None:
    rig = await answered()
    await stream(rig, 90 + 8.1 + 0.4, 0.9)
    assert event(rig, "voice.session_end")["reason"] == "idle_close"


async def test_a_server_message_restarts_the_talk_limit() -> None:
    rig = await answered()
    await stream(rig, 60, 0.9)
    await arm(rig)
    await stream(rig, 60, 0.9)
    assert rig.session.state == "live"


async def test_speaking_is_reported_at_most_every_two_seconds() -> None:
    rig = Rig(gauge=FakeGauge())
    await rig.go_live()
    await stream(rig, 5, 0.9)
    assert speaking(rig) == 3


async def test_silence_is_not_reported_as_speaking() -> None:
    rig = Rig(gauge=FakeGauge())
    await rig.go_live()
    await stream(rig, 5, 0.1)
    assert speaking(rig) == 0


async def test_the_gauge_resets_at_the_wake_and_after_playback_and_skips_muted_audio() -> None:
    rig = Rig(gauge=FakeGauge())
    await rig.go_live()
    assert rig.gauge is not None
    assert rig.gauge.resets == 1
    await stream(rig, 0.16, 0.9)
    await say(rig)
    await stream(rig, 0.8, 0.9)
    assert rig.gauge.calls == 2
    rig.speaker.is_busy = False
    rig.clock.advance(0.31)
    await stream(rig, 0.08, 0.9)
    assert rig.gauge.resets == 2
    assert speaking(rig) == 0  # the two frames before the answer do not count towards three


async def test_without_a_gauge_everything_works_as_before() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0))
    await rig.go_live()
    for _ in range(100):  # 8 s: with nothing to judge speech, silence is not assumed
        rig.clock.advance(0.08)
        await rig.session.on_frame(tone(900))
    await settle()
    assert rig.session.state == "live"
    assert len(rig.socket.audio()) == 100
    assert speaking(rig) == 0
    await arm(rig)
    rig.clock.advance(8.1)
    await rig.session.on_frame(tone(900))  # loud audio no longer holds the session
    await settle()
    assert rig.session.state == "idle"


async def test_a_gauge_that_fails_is_dropped_for_the_session_only() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge())
    await rig.go_live()
    assert rig.gauge is not None
    rig.gauge.error = RuntimeError("onnx")
    await stream(rig, 8, 0.0)
    assert rig.session.state == "live"
    assert len(rig.socket.audio()) == 100
    assert rig.gauge.calls == 1
    assert ("warning", "voice.vad_failed", {"error": "RuntimeError"}) in rig.log.events
    rig.gauge.error = None
    rig.socket.end()
    await settle()
    await rig.go_live()
    await stream(rig, 0.08, 0.0)
    assert rig.gauge.calls == 2


async def test_a_gauge_that_fails_while_connecting_does_not_end_the_session() -> None:
    rig = Rig(gauge=FakeGauge())
    assert rig.gauge is not None
    rig.gauge.error = RuntimeError("onnx")
    await rig.wake()
    await rig.session.on_frame(FRAME)
    rig.socket.push({"type": "ready"})
    await settle()
    assert rig.session.state == "live"
    assert len(rig.socket.audio()) == 1


# ---------------------------------------------------------------- hold until someone speaks


def heard(rig: Rig) -> list[int]:
    return [round(middle(c) / 100) * 100 for c in rig.socket.audio()]


async def mic(rig: Rig, score: float, *values: int) -> None:
    assert rig.gauge is not None
    rig.gauge.default = score
    for value in values:
        await rig.session.on_frame(tone(value))


async def say(rig: Rig) -> None:
    """Byte answers: its audio arrives and the speaker starts playing it."""
    rig.socket.push(bytes(48))
    await settle()
    rig.speaker.is_busy = True


async def test_speech_over_the_chime_reaches_the_model() -> None:
    rig = Rig(SessionConfig(echo_tail_seconds=0.3), gauge=FakeGauge())
    await rig.wake()
    rig.speaker.is_busy = True  # the chime
    await mic(rig, 0.9, 100, 200, 300)
    rig.socket.push({"type": "ready"})
    await settle()
    await mic(rig, 0.9, 400)  # ready came before the chime ended
    rig.speaker.is_busy = False
    await mic(rig, 0.9, 500)
    assert heard(rig) == [100, 200, 300, 400, 500]
    assert "voice.barge_in" not in rig.log.names()


async def test_silence_after_a_wake_sends_nothing() -> None:
    rig = Rig(SessionConfig(no_speech_seconds=6.0), gauge=FakeGauge())
    await rig.wake()
    await mic(rig, 0.0, 100, 200)
    rig.socket.push({"type": "ready"})
    await settle()
    await stream(rig, 6.2, 0.1)
    assert rig.socket.audio() == []
    assert event(rig, "voice.session_end")["reason"] == "no_speech"


@pytest.mark.parametrize("before_ready", [True, False])
async def test_audio_before_the_first_speech_is_trimmed(before_ready: bool) -> None:
    rig = Rig(gauge=FakeGauge())
    await (rig.wake() if before_ready else rig.go_live())
    await mic(rig, 0.0, 100, 200, 300, 400, 500, 600)
    await mic(rig, 0.9, 700, 800, 900)
    if before_ready:
        await mic(rig, 0.0, 1000)  # everything after the first speech is kept
        rig.socket.push({"type": "ready"})
        await settle()
    else:
        await mic(rig, 0.0, 1000)
    assert heard(rig) == [500, 600, 700, 800, 900, 1000]


async def test_held_frames_keep_their_order_across_ready() -> None:
    rig = Rig(gauge=FakeGauge())
    await rig.wake()
    await mic(rig, 0.9, 100)
    rig.socket.push({"type": "ready"})
    await settle()
    assert rig.socket.audio() == []
    await mic(rig, 0.9, 200, 300, 400)
    assert heard(rig) == [100, 200, 300, 400]


async def test_a_gauge_that_fails_while_holding_sends_what_is_held() -> None:
    rig = Rig(gauge=FakeGauge())
    await rig.go_live()
    await mic(rig, 0.0, 100, 200)
    assert rig.gauge is not None
    rig.gauge.error = RuntimeError("onnx")
    await mic(rig, 0.0, 300)
    assert heard(rig) == [100, 200, 300]


async def spoke_then_byte_answered() -> Rig:
    rig = Rig(SessionConfig(echo_tail_seconds=0.3), gauge=FakeGauge())
    await rig.go_live()
    await mic(rig, 0.9, 100, 100, 100)
    await say(rig)
    await mic(rig, 0.9, 200)  # Byte's own voice
    rig.speaker.is_busy = False
    rig.socket.sent.clear()
    return rig


async def tail(rig: Rig, score: float, after: float) -> None:
    await mic(rig, score, 300, 400)  # inside the echo tail
    assert rig.socket.audio() == []
    rig.clock.advance(0.31)
    await mic(rig, after, 500)
    assert rig.socket.audio() == []  # one frame cannot tell
    await mic(rig, after, 600)


async def test_owner_talking_through_the_echo_tail_is_sent() -> None:
    rig = await spoke_then_byte_answered()
    await tail(rig, 0.9, 0.9)
    await mic(rig, 0.9, 700)
    assert heard(rig) == [300, 400, 500, 600, 700]


async def test_byte_echo_alone_is_dropped() -> None:
    rig = await spoke_then_byte_answered()
    await tail(rig, 0.9, 0.1)
    await mic(rig, 0.1, 700)
    assert heard(rig) == [500, 600, 700]


async def test_a_tail_cut_by_more_playback_is_not_sent_later() -> None:
    rig = await spoke_then_byte_answered()
    await mic(rig, 0.9, 300)
    rig.speaker.is_busy = True
    await mic(rig, 0.9, 400)
    rig.speaker.is_busy = False
    rig.clock.advance(0.31)
    await mic(rig, 0.9, 500, 600)
    assert heard(rig) == [500, 600]


async def test_a_gauge_that_fails_in_the_echo_tail_sends_it() -> None:
    rig = await spoke_then_byte_answered()
    await mic(rig, 0.9, 300)
    assert rig.gauge is not None
    rig.gauge.error = RuntimeError("onnx")
    rig.clock.advance(0.31)
    await mic(rig, 0.9, 400)
    assert heard(rig) == [300, 400]


async def test_a_gauge_that_fails_inside_the_tail_leaves_no_hole() -> None:
    rig = await spoke_then_byte_answered()
    await mic(rig, 0.9, 300)
    assert rig.gauge is not None
    rig.gauge.error = RuntimeError("onnx")
    await mic(rig, 0.9, 400, 500)
    rig.clock.advance(0.31)
    await mic(rig, 0.9, 600)
    assert heard(rig) == [300, 400, 500, 600]


# ---------------------------------------------------------------- one-word commands

WAITING = SessionConfig(no_speech_seconds=6.0)


async def word(rig: Rig, *values: int) -> None:
    """A short word: two frames the strict rule does not count."""
    assert rig.gauge is not None
    rig.gauge.scores = [0.6, 0.55]
    await mic(rig, 0.0, *(values or (700, 800)))


async def test_a_short_word_is_sent_with_its_lead_in_and_is_not_talk() -> None:
    rig = await answered()
    await mic(rig, 0.0, 100, 200, 300, 400, 500, 600)
    rig.clock.advance(7)
    await word(rig)
    assert heard(rig) == [500, 600, 700, 800]
    assert speaking(rig) == 0
    rig.clock.advance(1.1)  # 8.1 s after the answer: the word did not hold the clock
    await mic(rig, 0.0, 900)
    await settle()
    assert event(rig, "voice.session_end")["reason"] == "idle_close"
    assert event(rig, "voice.session_end")["heard_speech"] is False


async def test_one_soft_frame_sends_nothing() -> None:
    rig = Rig(gauge=FakeGauge([0.6, 0.0, 0.6, 0.0]))
    await rig.go_live()
    await mic(rig, 0.0, 100, 200, 300, 400)
    assert rig.socket.audio() == []


async def test_no_speech_counts_from_the_first_short_word_only() -> None:
    rig = Rig(WAITING, gauge=FakeGauge())
    await rig.go_live()
    rig.clock.advance(5)
    await word(rig)
    rig.clock.advance(5)
    await word(rig)  # a TV: must not postpone the close
    rig.clock.advance(0.9)
    await mic(rig, 0.0, 900)
    await settle()
    assert rig.session.state == "live"
    rig.clock.advance(0.2)
    await mic(rig, 0.0, 900)
    await settle()
    assert event(rig, "voice.session_end")["reason"] == "no_speech"


@pytest.mark.parametrize(
    "answer", [{"type": "transcript", "role": "user", "text": "x", "final": True}, bytes(48)]
)
async def test_an_answer_to_a_short_word_keeps_the_session(
    answer: dict[str, object] | bytes,
) -> None:
    rig = Rig(WAITING, gauge=FakeGauge())
    await rig.go_live()
    await word(rig)
    rig.socket.push(answer)
    await settle()
    rig.clock.advance(10)
    await mic(rig, 0.0, 900)
    await settle()
    assert rig.session.state == "live"


async def test_a_slow_connect_does_not_eat_into_the_no_speech_count() -> None:
    rig = Rig(WAITING, gauge=FakeGauge())
    await rig.wake()
    await mic(rig, 0.0, 100, 200, 300, 400, 500, 600)
    await word(rig)
    rig.clock.advance(4)
    rig.socket.push({"type": "ready"})
    await settle()
    assert heard(rig) == [500, 600, 700, 800]
    rig.clock.advance(5.9)  # 9.9 s after the word, 5.9 s after live
    await mic(rig, 0.0, 900)
    await settle()
    assert rig.session.state == "live"
    rig.clock.advance(0.2)
    await mic(rig, 0.0, 900)
    await settle()
    assert event(rig, "voice.session_end")["reason"] == "no_speech"


async def test_a_low_speech_threshold_also_lowers_the_soft_rule() -> None:
    rig = Rig(SessionConfig(speech_threshold=0.3), gauge=FakeGauge([0.35, 0.35]))
    await rig.go_live()
    await mic(rig, 0.0, 100, 200)
    assert heard(rig) == [100, 200]


async def test_a_short_word_is_saved_as_a_command_in_any_turn() -> None:
    rig = await recording()
    await word(rig, 100, 200)
    await say(rig)
    rig.speaker.is_busy = False
    rig.clock.advance(1)
    await mic(rig, 0.0, 10, 20, 30, 40)
    await word(rig)
    rig.socket.end()
    await flush()
    assert saved(rig, "command") == [[100, 200], [30, 40, 700, 800]]


async def test_a_gauge_that_fails_after_a_short_word_marks_no_later_command() -> None:
    rig = await recording()
    await word(rig)
    await say(rig)
    rig.speaker.is_busy = False
    rig.clock.advance(1)
    assert rig.gauge is not None
    rig.gauge.error = RuntimeError("onnx")
    await mic(rig, 0.0, 900, 1000)
    rig.socket.end()
    await flush()
    assert len(saved(rig, "command")) == 1


# ---------------------------------------------------------------- minimum wake peak

PEAKY = SessionConfig(threshold=0.5, patience=2, min_peak=0.87)


async def test_low_peak_does_not_open_a_conversation() -> None:
    rig = Rig(PEAKY)
    await feed(rig, 0.8, 0.86, 0.8, 0.1)
    assert rig.session.state == "idle"
    assert ("info", "voice.wake_rejected", {"frames": 3, "score": 0.86}) in rig.log.events


async def test_a_peak_reached_after_patience_opens() -> None:
    rig = Rig(PEAKY)
    await feed(rig, 0.6, 0.6, 0.9)
    assert rig.session.state == "connecting"
    assert event(rig, "voice.wake")["frames"] == 3


async def test_an_old_peak_does_not_help_the_next_wake() -> None:
    rig = Rig(replace(PEAKY, cooldown_seconds=2.0))
    await rig.go_live_with(0.9, 0.9)
    rig.socket.end()
    await settle()
    await feed(rig, 0.95)  # deaf: during the cooldown
    rig.clock.advance(2.1)
    await feed(rig, 0.6, 0.6)
    assert rig.session.state == "idle"


async def test_low_peak_still_stops_an_alarm() -> None:
    rig = Rig(PEAKY)
    rig.ringing = True
    await feed(rig, 0.6)
    assert "voice.ring_stopped" in rig.log.names()


async def test_low_peak_still_cuts_byte_off() -> None:
    rig = Rig(PEAKY)
    await rig.go_live_with(0.9, 0.9)
    rig.speaker.is_busy = True
    await feed(rig, 0.6, 0.6)
    assert "voice.barge_in" in rig.log.names()


# ---------------------------------------------------------------- near misses and commands

KEEPING = SessionConfig(preroll_seconds=0.16, echo_tail_seconds=0.3)


def saved(rig: Rig, kind: str) -> list[list[int]]:
    """The first sample of every frame of each recording of this kind."""
    return [np.frombuffer(p, dtype=np.int16)[::1280].tolist() for p, _, k in rig.clips if k == kind]


async def flush() -> None:
    """Wait for the writer threads; nothing can be written after it."""
    await settle()
    await asyncio.get_running_loop().shutdown_default_executor()


async def recording() -> Rig:
    rig = Rig(KEEPING, gauge=FakeGauge())
    await rig.go_live()
    return rig


async def test_a_rejected_wake_saves_the_preroll_as_a_near_miss() -> None:
    rig = Rig(replace(PEAKY, preroll_seconds=0.16))
    await feed(rig, 0.6, frame=tone(1))
    await feed(rig, 0.1, frame=tone(2))
    assert rig.clips == [(tone(1) + tone(2), 0.6, "near")]
    assert event(rig, "voice.wake_rejected") == {"frames": 1, "score": 0.6, "clip": "clip1.wav"}


async def test_a_near_miss_over_byte_holds_what_was_just_heard() -> None:
    rig = Rig(replace(PEAKY, preroll_seconds=0.16))
    await feed(rig, 0.9, 0.9, frame=tone(1))
    rig.socket.push({"type": "ready"})
    await say(rig)
    await feed(rig, 0.6, frame=tone(2))
    await feed(rig, 0.1, frame=tone(3))
    assert saved(rig, "near") == [[2, 3]]


async def test_a_barge_in_is_not_a_near_miss() -> None:
    rig = Rig(KEEPING)
    await rig.go_live()
    rig.speaker.is_busy = True
    await rig.wake()
    await rig.session.on_frame(FRAME)
    assert "voice.wake_rejected" not in rig.log.names()
    assert [k for _, _, k in rig.clips] == ["wake"]


async def test_a_command_is_what_was_sent_until_byte_answers() -> None:
    rig = await recording()
    await mic(rig, 0.0, 100, 200, 300, 400, 500, 600)
    await mic(rig, 0.9, 700, 800, 900)
    await mic(rig, 0.0, 1000)
    assert saved(rig, "command") == []
    await say(rig)
    await flush()
    assert saved(rig, "command") == [[500, 600, 700, 800, 900, 1000]]
    assert [s for _, s, k in rig.clips if k == "command"] == [0.0]


async def test_speech_held_while_connecting_is_in_the_command() -> None:
    rig = Rig(KEEPING, gauge=FakeGauge())
    await rig.wake()
    await mic(rig, 0.9, 100, 200, 300)
    rig.socket.push({"type": "ready"})
    await say(rig)
    await flush()
    assert saved(rig, "command") == [[100, 200, 300]]


async def test_a_later_turn_starts_at_the_speech_not_at_the_silence() -> None:
    rig = await recording()
    await mic(rig, 0.9, 100, 100, 100)
    await say(rig)
    rig.speaker.is_busy = False
    rig.clock.advance(1)
    await mic(rig, 0.0, 10, 20, 30, 40, 50, 60)
    await mic(rig, 0.9, 700, 800, 900)
    await say(rig)
    await flush()
    assert saved(rig, "command")[1] == [50, 60, 700, 800, 900]


async def test_speech_through_the_echo_tail_is_kept_whole_in_the_command() -> None:
    rig = await spoke_then_byte_answered_keeping()
    await mic(rig, 0.9, 300, 400, 410, 420)
    rig.clock.advance(0.31)
    await mic(rig, 0.9, 500, 600, 700)
    await say(rig)
    await flush()
    assert saved(rig, "command")[1] == [300, 400, 410, 420, 500, 600, 700]


async def spoke_then_byte_answered_keeping() -> Rig:
    rig = await recording()
    await mic(rig, 0.9, 100, 100, 100)
    await say(rig)
    await mic(rig, 0.9, 200)  # Byte's own voice
    rig.speaker.is_busy = False
    return rig


async def test_silence_after_an_answer_saves_no_command() -> None:
    rig = await spoke_then_byte_answered_keeping()
    rig.clock.advance(1)
    await mic(rig, 0.0, 10, 20, 30)
    rig.socket.end()
    await flush()
    assert len(saved(rig, "command")) == 1


async def test_a_session_with_no_speech_saves_no_command() -> None:
    rig = await recording()
    await mic(rig, 0.0, 100, 200)
    rig.socket.end()
    await flush()
    assert saved(rig, "command") == []


async def test_an_unanswered_command_is_saved_when_the_session_ends() -> None:
    rig = await recording()
    await mic(rig, 0.9, 100, 200, 300)
    rig.socket.end()
    await flush()
    assert saved(rig, "command") == [[100, 200, 300]]


async def test_the_rest_of_a_cut_answer_does_not_end_the_next_command() -> None:
    rig = await recording()
    await say(rig)
    await rig.wake()  # barge-in
    rig.speaker.is_busy = False
    rig.clock.advance(0.4)
    await mic(rig, 0.9, 100, 200, 300)
    rig.socket.push(bytes(48))
    await settle()
    await mic(rig, 0.9, 400)
    rig.socket.end()
    await flush()
    assert saved(rig, "command") == [[100, 200, 300, 400]]


async def test_a_command_stops_at_thirty_seconds() -> None:
    rig = await recording()
    await stream(rig, 31, 0.9)
    rig.socket.end()
    await flush()
    assert [len(c) for c in saved(rig, "command")] == [375]


async def test_clips_off_records_no_command_and_no_near_miss() -> None:
    rig = Rig(replace(PEAKY, preroll_seconds=0.0), gauge=FakeGauge())
    await feed(rig, 0.6, 0.1)
    await rig.go_live_with(0.9, 0.9)
    await mic(rig, 0.9, 100, 200, 300)
    rig.socket.end()
    await flush()
    assert rig.clips == []


async def test_without_a_gauge_no_command_is_recorded() -> None:
    rig = Rig(KEEPING)
    await rig.go_live()
    await rig.session.on_frame(tone(100))
    rig.socket.end()
    await flush()
    assert saved(rig, "command") == []


async def test_a_command_that_cannot_be_written_leaves_the_session_live() -> None:
    rig = await recording()
    await mic(rig, 0.9, 100, 200, 300)
    rig.clip_error = RuntimeError("disk")
    await say(rig)
    await flush()
    assert rig.session.state == "live"
    assert ("warning", "voice.clip_failed", {"error": "RuntimeError"}) in rig.log.events


async def test_a_slow_disk_does_not_hold_back_the_answer() -> None:
    rig = await recording()
    await mic(rig, 0.9, 100, 200, 300)
    rig.clip_gate = threading.Event()
    try:
        await say(rig)
        rig.socket.push(b"\x02\x00")
        await settle()
        assert rig.speaker.played[-1] == b"\x02\x00"
        assert saved(rig, "command") == []  # still being written
    finally:
        rig.clip_gate.set()
    await flush()
    assert len(saved(rig, "command")) == 1


async def test_a_stranger_opens_nothing_and_the_clip_is_kept_as_a_near_miss() -> None:
    rig = Rig(SessionConfig(preroll_seconds=1.0, cooldown_seconds=2.0))
    rig.is_owner = lambda: False
    await rig.wake()
    assert rig.session.state == "idle"
    assert (rig.sockets, rig.speaker.played) == ([], [])
    assert [kind for _, _, kind in rig.clips] == ["near"]
    assert rig.detector.resets == 1
    assert "voice.not_owner" in rig.log.names()
    await rig.wake()  # inside the cooldown: a TV does not ask again and again
    assert len(rig.clips) == 1


async def test_a_failing_filter_lets_the_wake_through_and_says_so_once() -> None:
    rig = Rig()

    def broken() -> bool:
        raise ValueError("features")

    rig.is_owner = broken
    await rig.wake()
    assert rig.session.state == "connecting"
    rig.socket.end()
    await settle()
    await rig.wake()
    assert len(rig.sockets) == 2
    assert rig.log.names().count("voice.owner_failed") == 1


async def test_stopping_an_alarm_and_cutting_byte_off_never_ask_who_it_is() -> None:
    asked: list[str] = []
    rig = Rig()

    def who() -> bool:
        asked.append(rig.session.state)
        return True

    rig.is_owner = who
    rig.ringing = True
    await rig.wake()
    rig.ringing = False
    assert asked == []
    await rig.go_live()
    rig.socket.push(b"\x00\x00" * 100)
    await settle()
    rig.speaker.is_busy = True
    rig.detector.wake_next = True
    await rig.session.on_frame(FRAME)
    assert "voice.barge_in" in rig.log.names()
    assert asked == ["idle"]  # only when the conversation opened
