from __future__ import annotations

import sys
from types import ModuleType

import numpy as np
import pytest

from tests.fakes.logger import RecordingLogger
from voice.speech import load_gauge


class FakeVad:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str, int]] = []
        self.resets = 0

    def predict(self, x: np.ndarray, frame_size: int) -> np.float32:
        self.calls.append((len(x), str(x.dtype), frame_size))
        return np.float32(0.75)

    def reset_states(self) -> None:
        self.resets += 1


def install(monkeypatch: pytest.MonkeyPatch, vad: object) -> None:
    module = ModuleType("openwakeword.vad")
    module.VAD = vad  # pyright: ignore[reportAttributeAccessIssue]
    monkeypatch.setitem(sys.modules, "openwakeword.vad", module)


def test_the_gauge_scores_int16_samples_in_640_sample_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vad = FakeVad()
    install(monkeypatch, lambda: vad)
    gauge = load_gauge(RecordingLogger())
    assert gauge is not None
    score = gauge(bytes(2560))
    assert type(score) is float
    assert score == 0.75
    gauge(bytes(2561))  # a torn frame is trimmed, not an error
    assert vad.calls == [(1280, "int16", 640), (1280, "int16", 640)]
    gauge.reset()
    assert vad.resets == 1


def broken() -> None:
    raise RuntimeError("no model file")


@pytest.mark.parametrize(("vad", "error"), [(broken, "RuntimeError"), (None, "ImportError")])
def test_a_gauge_that_cannot_load_is_none(
    monkeypatch: pytest.MonkeyPatch, vad: object, error: str
) -> None:
    if vad is None:
        monkeypatch.setitem(sys.modules, "openwakeword.vad", ModuleType("openwakeword.vad"))
    else:
        install(monkeypatch, vad)
    log = RecordingLogger()
    assert load_gauge(log) is None
    assert ("warning", "voice.vad_unavailable", {"error": error}) in log.events
