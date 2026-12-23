"""Silero VAD behind the SpeechGauge protocol."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from app.ports.logger import LoggerPort
    from voice.session import SpeechGauge


class SileroGauge:
    def __init__(self) -> None:
        from openwakeword.vad import VAD  # noqa: PLC0415 - a failed import must not stop the boot

        # its own instance: the one inside the wake model keeps separate recurrent state
        self._vad = VAD()

    def __call__(self, frame: bytes) -> float:
        samples = np.frombuffer(frame[: len(frame) - len(frame) % 2], dtype=np.int16)
        return float(self._vad.predict(samples, 640))

    def reset(self) -> None:
        self._vad.reset_states()


def load_gauge(log: LoggerPort) -> SpeechGauge | None:
    try:
        return SileroGauge()
    except Exception as exc:  # without it the sessions still work, on transcripts alone
        log.warning("voice.vad_unavailable", error=type(exc).__name__)
        return None
