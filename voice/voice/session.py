"""Wake word → live conversation state machine.

Hardware-free: the microphone frames, socket, speaker, detector and clock are injected.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol, cast

import numpy as np
from scipy.signal import resample_poly

from voice.notifications import WAKE_CHIME

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from app.ports.logger import LoggerPort
    from voice.clips import ClipKind

FRAME_SECONDS = 0.08  # 1280 samples of PCM16 mono at 16 kHz
AGENT_BYTES_PER_SECOND = 24_000 * 2
SPEAKING_EVERY_SECONDS = 2.0
PRE_SPEECH_EXTRA_FRAMES = 2  # kept before the first speech, on top of the run that detects it
# A one-word command rarely passes the strict speech rule. This softer one only opens the tap: it
# takes more room noise for speech, so it must not hold a session open.
SOFT_SPEECH_THRESHOLD = 0.5
SOFT_SPEECH_FRAMES = 2
TAIL_CHECK_FRAMES = 2  # after the echo tail: both speech means the owner was talking through it
MAX_COMMAND_FRAMES = round(30 / FRAME_SECONDS)  # a recorded command keeps its first 30 s
ANSWER_SECONDS = 6.0  # how long a question waits for its answer to start

State = Literal["idle", "asking", "connecting", "live"]


class Socket(Protocol):
    async def send(self, message: str | bytes) -> None: ...
    async def close(self) -> None: ...
    def __aiter__(self) -> AsyncIterator[str | bytes]: ...


class Speaker(Protocol):
    def play(self, pcm: bytes) -> None: ...
    def busy(self) -> bool: ...
    def clear(self) -> int:
        """Drop queued audio; return the milliseconds of the current response already played."""
        ...


class Detector(Protocol):
    def __call__(self, frame: bytes) -> float:
        """The wake word score of this frame, 0..1."""
        ...

    def reset(self) -> None: ...


class SpeechGauge(Protocol):
    def __call__(self, frame: bytes) -> float:
        """How likely this frame is speech, 0..1."""
        ...

    def reset(self) -> None: ...


@dataclass(frozen=True, slots=True)
class SessionConfig:
    """Defaults switch every guard off; VoiceSettings holds the values the daemon runs with."""

    segment: str = "auto"
    idle_seconds: float = 8.0
    buffer_seconds: float = 5.0
    echo_tail_seconds: float = 0.3
    threshold: float = 0.5
    patience: int = 1  # consecutive frames over the threshold before a wake
    min_peak: float = 0.0  # a conversation also needs one of those frames this high
    cooldown_seconds: float = 0.0  # deaf after a session, so its tail cannot wake us again
    no_speech_seconds: float = 0.0  # close a session nobody speaks in; 0 = never
    speech_threshold: float = 0.7
    speech_frames: int = 3  # in a row over the threshold: a shorter burst is a click
    max_talk_seconds: float = 90.0  # speech with no server message stops counting: a TV
    preroll_seconds: float = 0.0  # pre-roll of wake and near-miss clips; 0 = record nothing


def upsample_16k_to_24k(frame: bytes) -> bytes:
    # ponytail: resampling per 80 ms frame leaves small edge artifacts; use a stateful
    # resampler if recognition suffers.
    samples = np.frombuffer(frame, dtype=np.int16)
    return np.clip(resample_poly(samples, 3, 2), -32768, 32767).astype(np.int16).tobytes()


def _discard_clip(_pcm: bytes, _score: float, _kind: ClipKind) -> str | None:
    return None


def rms(frame: bytes) -> int:
    usable = len(frame) - len(frame) % 2  # a torn frame must not crash the mic loop
    samples = np.frombuffer(frame[:usable], dtype=np.int16).astype(np.float64)
    return round(float(np.sqrt(np.mean(samples**2)))) if samples.size else 0


@dataclass(slots=True)
class _Stats:
    """Content-free numbers about one session, for voice.session_end."""

    started: float = 0.0
    live_at: float = 0.0
    reason: str = "socket_closed"
    user_turns: int = 0
    agent_bytes: int = 0
    heard_speech: bool = False
    soft_at: float | None = None  # first soft detection
    peak_rms: int = 0


class VoiceSession:
    def __init__(
        self,
        *,
        detector: Detector,
        connect: Callable[[], Awaitable[Socket]],
        speaker: Speaker,
        clock: Callable[[], float],
        log: LoggerPort,
        config: SessionConfig,
        ringing: Callable[[], bool] = lambda: False,
        interrupt: Callable[[], bool] = lambda: False,
        save_clip: Callable[[bytes, float, ClipKind], str | None] = _discard_clip,
        speech: SpeechGauge | None = None,
        is_owner: Callable[[], bool] = lambda: True,
        owner_filtering: Callable[[], bool] = lambda: False,
    ) -> None:
        self._detector = detector
        self._ringing = ringing
        self._interrupt = interrupt
        self._save_clip = save_clip
        self._speech = speech
        self._is_owner = is_owner
        self._owner_filtering = owner_filtering
        self._answer_until = 0.0
        self._owner_failed = False
        self._gauge = speech  # this session's; None once it fails
        self._speech_run = 0
        self._soft_run = 0
        self._talk_since: float | None = None
        self._reported_at = float("-inf")
        self._was_muted = False
        self._spoken = False  # nothing leaves this machine until someone speaks
        self._tail: list[bytes] = []  # heard in the echo tail, not yet known to be the owner
        self._after_tail: list[bytes] = []
        self._command: list[bytes] = []  # sent to the server in this user turn
        self._command_heard = False
        self._connect = connect
        self._speaker = speaker
        self._clock = clock
        self._log = log
        self._cfg = config
        self._state: State = "idle"
        self._buffer: deque[bytes] = deque(
            maxlen=max(1, round(config.buffer_seconds / FRAME_SECONDS))
        )
        self._preroll: deque[bytes] = deque(maxlen=round(config.preroll_seconds / FRAME_SECONDS))
        self._ws: Socket | None = None
        self._link: asyncio.Task[None] | None = None
        self._last_activity = 0.0
        self._unmute_at = 0.0
        self._barged = False  # the owner cut Byte off: drop the rest of that answer
        self._idle_armed = False
        self._deaf_until = 0.0
        self._hits = 0
        self._peak = 0.0
        self._stats = _Stats()

    @property
    def state(self) -> State:
        return self._state

    async def run(self, mic: AsyncIterator[bytes]) -> None:
        try:
            async for frame in mic:
                await self.on_frame(frame)
        finally:
            if self._link is not None:
                self._link.cancel()
                await asyncio.gather(self._link, return_exceptions=True)

    async def on_frame(self, frame: bytes) -> None:
        if self._preroll.maxlen:
            self._preroll.append(frame)  # in every state: a near miss can happen over Byte
        if self._state == "idle":
            self._watch_wake(frame)
        elif self._state == "asking":
            self._watch_wake(frame)
            if self._state == "asking":
                self._await_answer(frame)
        elif self._state == "connecting":
            # without a gauge there is nothing to hold for: the wake chime must not reach the model
            if self._speech is None and self._muted():
                return
            self._hold(frame, self._hear(frame))
        else:
            await self._relay(frame)

    def _watch_wake(self, frame: bytes) -> None:
        if not self._heard_wake(self._detector(frame), self._cfg.min_peak):
            return
        if self._interrupt():  # the wake word stopped an alarm: no conversation, no tokens
            self._detector.reset()
            self._hits = 0
            self._peak = 0.0
            self._log.info("voice.ring_stopped")
            self._deaf_until = self._clock() + self._cfg.cooldown_seconds
        elif not self._owner_said_it():
            self._refuse_wake()
        else:
            self._open_link()

    def listen(self) -> None:
        """Byte asked something: take an answer for a few seconds, without the wake word."""
        # the owner filter judges only "Ei Byte": with it on, only that may open a session
        if self._state != "idle" or self._speech is None or self._owner_filtering():
            return
        self._gauge = self._speech
        self._reset_gauge()  # one that fails here ends the window on its first frame
        self._buffer.clear()
        self._stats = _Stats()
        self._spoken = False
        # the speaker has only just stopped: its echo tail is not the answer
        self._unmute_at = self._clock() + self._cfg.echo_tail_seconds
        self._was_muted = True
        self._answer_until = self._unmute_at + ANSWER_SECONDS
        self._state = "asking"

    def _await_answer(self, frame: bytes) -> None:
        """Hold what is heard, as while connecting, until it is speech or the time is up."""
        if not self._muted():
            speaking = self._hear(frame)
            if self._gauge is None:  # deaf now, and _hold would take that for speech
                self._stop_asking()
                return
            self._hold(frame, speaking)
            if self._spoken:
                self._log.info("voice.answer")
                self._start_link()
                return
        if self._clock() >= self._answer_until:
            self._log.info("voice.question_unanswered")
            self._stop_asking()

    def _stop_asking(self) -> None:
        self._state = "idle"
        self._buffer.clear()
        self._unmute_at = 0.0
        self._was_muted = False

    def _hold(self, frame: bytes, speaking: bool) -> None:
        self._buffer.append(frame)
        self._spoken = self._spoken or self._gauge is None  # it failed: never lose words
        heard = speaking or self._heard_word()
        self._command_heard = self._command_heard or heard
        if self._spoken:
            return
        while len(self._buffer) > self._lead_frames():
            self._buffer.popleft()
        self._spoken = heard

    def _heard_wake(self, score: float, min_peak: float = 0.0) -> bool:
        """True once `patience` frames in a row score over the threshold, outside the cooldown,
        with a peak of at least `min_peak`.

        While an alarm rings one frame is enough, with no cooldown and no minimum peak: the ring
        masks the phrase, and stopping it opens no session, so a false wake costs no tokens."""
        ringing = self._ringing()
        if not ringing and self._clock() < self._deaf_until:
            self._hits = 0
            return False
        if score > self._cfg.threshold:
            self._peak = max(self._peak, score) if self._hits else score
            self._hits += 1
            if ringing:
                return True
            return self._hits >= self._cfg.patience and self._peak >= min_peak
        if self._hits:  # a near miss: how close it came tells whether the threshold is right
            fields: dict[str, object] = {"frames": self._hits, "score": round(self._peak, 3)}
            if self._preroll:
                clip = self._save_clip(b"".join(self._preroll), self._peak, "near")
                if clip is not None:
                    fields["clip"] = clip
            self._log.info("voice.wake_rejected", **fields)
        self._hits = 0
        self._peak = 0.0
        return False

    def _owner_said_it(self) -> bool:
        try:
            return self._is_owner()
        except Exception as exc:  # a broken filter must not leave the owner unheard
            if not self._owner_failed:
                self._owner_failed = True
                self._log.warning("voice.owner_failed", error=type(exc).__name__)
            return True

    def _refuse_wake(self) -> None:
        fields: dict[str, object] = {"score": round(self._peak, 3)}
        if self._preroll:
            clip = self._save_clip(b"".join(self._preroll), self._peak, "near")
            if clip is not None:
                fields["clip"] = clip
        self._log.info("voice.not_owner", **fields)
        self._detector.reset()
        self._hits = 0
        self._peak = 0.0
        self._deaf_until = self._clock() + self._cfg.cooldown_seconds

    def _open_link(self) -> None:
        """A wake: forget what came before it and chime."""
        self._buffer.clear()
        self._stats = _Stats()
        self._gauge = self._speech
        self._reset_gauge()
        self._spoken = self._gauge is None
        fields: dict[str, object] = {"score": round(self._peak, 3), "frames": self._hits}
        if self._preroll:
            clip = self._save_clip(b"".join(self._preroll), self._peak, "wake")
            if clip is not None:
                fields["clip"] = clip
        self._log.info("voice.wake", **fields)
        self._speaker.play(WAKE_CHIME)
        self._start_link()

    def _start_link(self) -> None:
        self._state = "connecting"
        self._stats.started = self._clock()
        self._talk_since = None
        self._reported_at = float("-inf")
        self._hits = 0
        self._peak = 0.0
        self._link = asyncio.create_task(self._serve())

    async def _serve(self) -> None:
        try:
            self._ws = await self._connect()
            await self._ws.send(json.dumps({"type": "start", "segment": self._cfg.segment}))
            async for message in self._ws:
                if await self._handle(message):
                    break
        except Exception as exc:  # any failure must end in IDLE, or the daemon stays deaf
            self._stats.reason = "link_failed"
            fields: dict[str, str | int] = {"error": type(exc).__name__}
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(status, int):
                fields["status"] = status
            self._log.warning("voice.link_failed", **fields)
        finally:
            await self._finish()

    async def _handle(self, message: str | bytes) -> bool:
        """Process one server message; True means the session is over."""
        self._last_activity = self._clock()
        self._talk_since = None
        if isinstance(message, bytes):
            self._idle_armed = False
            if self._state == "live" and not self._barged:
                self._stats.agent_bytes += len(message)
                self._speaker.play(message)
                self._save_command()
            return False
        event = cast("dict[str, object]", json.loads(message))
        kind = event.get("type")
        if kind == "ready":
            await self._go_live()
        elif kind == "interrupt":
            self._barged = False
            await self._send_played()
        elif kind == "turn_done":
            self._barged = False
            self._idle_armed = True
        elif kind == "transcript" and event.get("role") == "user":
            self._idle_armed = False
            self._stats.heard_speech = True
            if event.get("final", True):
                self._stats.user_turns += 1
        elif kind == "error":
            self._stats.reason = "server_error"
            self._log.warning("voice.server_error", code=event.get("code"))
            return True
        elif kind == "closed":
            self._stats.reason = f"server_{event.get('reason')}"
            self._log.info("voice.server_closed", reason=event.get("reason"))
            return True
        return False

    async def _go_live(self) -> None:
        self._last_activity = self._clock()
        # state flips only after the drain, so frames arriving meanwhile stay in order
        while self._spoken and self._buffer:
            frame = self._buffer.popleft()
            self._record([frame], speaking=self._stats.heard_speech)
            await self._send(upsample_16k_to_24k(frame))
        self._state = "live"
        self._stats.live_at = self._clock()
        self._log.info(
            "voice.live", connect_ms=round((self._stats.live_at - self._stats.started) * 1000)
        )

    async def _send_played(self) -> None:
        played_ms = self._speaker.clear()
        await self._send(json.dumps({"type": "played", "audio_end_ms": played_ms}))

    async def _relay(self, frame: bytes) -> None:
        now = self._clock()
        # until Byte's audio arrives the speaker only plays the chime, which the gauge ignores
        if (self._speech is None or self._stats.agent_bytes) and self._muted():
            self._hold_tail(frame)
            # No AEC on this mic, so open speech over Byte would be its own echo: the wake word
            # is the barge-in. ponytail: upgrade to AEC or a headset for plain talk-over.
            if self._heard_wake(self._detector(frame)):
                await self._barge_in()
            return
        speaking = self._hear(frame)
        if speaking:
            self._talk_since = now if self._talk_since is None else self._talk_since
            if now - self._talk_since <= self._cfg.max_talk_seconds:
                self._last_activity = now
        if self._nobody_spoke(now):
            return await self._close("no_speech")
        if self._idle_armed and now - self._last_activity > self._cfg.idle_seconds:
            self._idle_armed = False
            self._log.info("voice.idle_close")
            return await self._close("idle_close")
        frames = self._outgoing(frame, speaking)
        # before any await: Byte's audio ends the turn
        self._record(frames, speaking or self._heard_word())
        with contextlib.suppress(Exception):  # the receive loop sees a dead socket and ends us
            for held in frames:
                await self._send(upsample_16k_to_24k(held))
            if speaking and now - self._reported_at >= SPEAKING_EVERY_SECONDS:
                self._reported_at = now
                await self._send(json.dumps({"type": "speaking"}))

    def _hold_tail(self, frame: bytes) -> None:
        """Keep and score what follows Byte's voice: the owner may already be answering."""
        deaf = self._gauge is None and not self._tail  # once held, a failure keeps it whole
        if deaf or not self._spoken or self._speaker.busy():
            return
        self._hear(frame)
        self._tail.append(frame)

    def _outgoing(self, frame: bytes, speaking: bool) -> list[bytes]:
        """The frames to send now that this one was heard."""
        if self._buffer or not self._spoken:
            self._hold(frame, speaking)
            return self._drain() if self._spoken else []
        if not self._tail:
            return [frame]
        self._after_tail.append(frame)
        if self._gauge is not None and len(self._after_tail) < TAIL_CHECK_FRAMES:
            return []
        # the run restarted when the speaker stopped, so it counts only frames since then
        owner = self._gauge is None or self._speech_run >= TAIL_CHECK_FRAMES
        frames = self._tail + self._after_tail if owner else self._after_tail[:]
        self._drop_tail()
        if owner and self._gauge is not None:
            self._command_heard = True
        return frames

    def _record(self, frames: list[bytes], speaking: bool) -> None:
        """Add what is being sent to this turn; until speech, only the lead-in is kept."""
        if not self._preroll.maxlen:  # recordings are off
            return
        self._command.extend(frames[: MAX_COMMAND_FRAMES - len(self._command)])
        if not self._command_heard:
            del self._command[: -self._lead_frames()]
        self._command_heard = self._command_heard or speaking

    def _save_command(self) -> None:
        """End the turn and write what was recorded, unless nobody spoke."""
        pcm = b"".join(self._command) if self._command_heard else b""
        self._command.clear()
        self._command_heard = False
        if pcm:  # up to 1 MB: off the loop and not awaited, so a slow disk delays nothing
            asyncio.get_running_loop().run_in_executor(None, self._write_command, pcm)

    def _write_command(self, pcm: bytes) -> None:
        try:
            self._save_clip(pcm, 0.0, "command")
        except Exception as exc:  # a recording must never end a session
            self._log.warning("voice.clip_failed", error=type(exc).__name__)

    def _lead_frames(self) -> int:
        return SOFT_SPEECH_FRAMES + PRE_SPEECH_EXTRA_FRAMES

    def _drain(self) -> list[bytes]:
        frames = list(self._buffer)
        self._buffer.clear()
        return frames

    def _drop_tail(self) -> None:
        self._tail.clear()
        self._after_tail.clear()

    async def _barge_in(self) -> None:
        self._detector.reset()
        self._barged = True
        self._idle_armed = False
        self._drop_tail()
        self._hits = 0  # this was a wake, not a near miss
        self._peak = 0.0
        self._log.info("voice.barge_in")
        with contextlib.suppress(Exception):  # the receive loop sees a dead socket and ends us
            await self._send_played()
        self._speaker.play(WAKE_CHIME)

    def _hear(self, frame: bytes) -> bool:
        """Note this frame; True while someone is speaking."""
        self._stats.peak_rms = max(self._stats.peak_rms, rms(frame))
        if self._gauge is None:
            return False
        try:
            score = self._gauge(frame)
        except Exception as exc:
            self._drop_gauge(exc)
            return False
        self._speech_run = self._speech_run + 1 if score >= self._cfg.speech_threshold else 0
        soft = min(SOFT_SPEECH_THRESHOLD, self._cfg.speech_threshold)
        self._soft_run = self._soft_run + 1 if score >= soft else 0
        if self._heard_word() and self._stats.soft_at is None:
            self._stats.soft_at = self._clock()
        if self._speech_run < self._cfg.speech_frames:
            return False
        self._stats.heard_speech = True
        return True

    def _heard_word(self) -> bool:
        """The soft rule, on the frame just heard."""
        return self._soft_run >= SOFT_SPEECH_FRAMES

    def _reset_gauge(self) -> None:
        self._speech_run = 0
        self._soft_run = 0
        if self._gauge is None:
            return
        try:
            self._gauge.reset()
        except Exception as exc:
            self._drop_gauge(exc)

    def _drop_gauge(self, exc: Exception) -> None:
        self._gauge = None
        self._soft_run = 0
        self._log.warning("voice.vad_failed", error=type(exc).__name__)

    def _nobody_spoke(self, now: float) -> bool:
        """A wake followed by silence: the wake word was a false alarm."""
        # never before live: connecting must not eat the time the server has to answer
        since = max(self._stats.live_at, self._stats.soft_at or 0.0)
        return (
            self._gauge is not None  # deaf to speech, silence cannot be told from a long request
            and self._cfg.no_speech_seconds > 0
            and not self._stats.heard_speech
            and self._stats.agent_bytes == 0
            and now - since > self._cfg.no_speech_seconds
        )

    async def _close(self, reason: str) -> None:
        self._stats.reason = reason
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()  # ends _serve's receive loop, which runs _finish

    def _muted(self) -> bool:
        """True while our own speaker plays, and for the echo tail after it."""
        now = self._clock()
        if self._speaker.busy():
            self._unmute_at = now + self._cfg.echo_tail_seconds
            self._last_activity = now
            self._was_muted = True
            self._drop_tail()
            return True
        if self._was_muted:  # the speaker just stopped: judge what follows on its own
            self._was_muted = False
            self._reset_gauge()
        return now < self._unmute_at

    async def _send(self, message: str | bytes) -> None:
        assert self._ws is not None
        await self._ws.send(message)

    async def _finish(self) -> None:
        ws, self._ws = self._ws, None
        self._save_command()  # before any await: a new wake or a cancel may follow
        self._state = "idle"
        self._buffer.clear()
        self._drop_tail()
        self._preroll.clear()  # the next clip must hold only audio heard while waiting
        self._unmute_at = 0.0
        self._was_muted = False
        self._barged = False
        self._idle_armed = False
        self._speaker.clear()
        self._detector.reset()
        self._deaf_until = self._clock() + self._cfg.cooldown_seconds
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
        s = self._stats
        self._log.info(
            "voice.session_end",
            reason=s.reason,
            seconds=round(self._clock() - s.started, 1),
            user_turns=s.user_turns,
            agent_seconds=round(s.agent_bytes / AGENT_BYTES_PER_SECOND, 1),
            heard_speech=s.heard_speech,
            peak_rms=s.peak_rms,
        )
        self._log.info("voice.idle")
