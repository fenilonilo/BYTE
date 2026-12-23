from __future__ import annotations

import json
import wave
from typing import TYPE_CHECKING

import numpy as np

from voice import replay as replay_module
from voice.replay import ReplayResult, main, replay
from voice.session import SessionConfig

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

CONFIG = SessionConfig(threshold=0.5, patience=2, min_peak=0.87)
LOUD, QUIET = 900, 600


class LevelDetector:
    """Scores a frame by its sample value: 900 is 0.9."""

    def __call__(self, frame: bytes) -> float:
        return int(np.frombuffer(frame, dtype=np.int16)[0]) / 1000

    def reset(self) -> None:
        pass


def clip(path: Path, value: int, frames: int = 2) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16_000)
        silence = np.zeros(1280, dtype=np.int16).tobytes()
        out.writeframes(silence + np.full(1280 * frames, value, dtype=np.int16).tobytes())


def recordings(tmp_path: Path) -> dict[str, str]:
    labels = {"a.wav": "eu", "b.wav": "eu", "c.wav": "nao", "d.wav": "nao", "e.wav": "nao"}
    for name, value in zip(labels, [LOUD, QUIET, LOUD, QUIET, QUIET], strict=True):
        clip(tmp_path / name, value)
    return {**labels, "rotated_away.wav": "eu", "skipped.wav": "descartar"}


def test_counts_the_clips_that_would_still_open_a_conversation(tmp_path: Path) -> None:
    result = replay(tmp_path, recordings(tmp_path), LevelDetector, CONFIG)
    assert result == ReplayResult(kept_owner=1, total_owner=2, kept_false=1, total_false=3)


def test_the_cli_prints_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps(recordings(tmp_path)))
    models: list[str] = []

    def detector(model: str, vad_threshold: float) -> LevelDetector:
        models.append(model)
        return LevelDetector()

    monkeypatch.setattr(replay_module, "_load_detector", detector)
    main([str(tmp_path), str(labels), "--model", "m.onnx", "--min-peak", "0"])
    # the daemon's patience of 3 is more than the two loud frames of each clip
    assert capsys.readouterr().out == (
        "Chamadas suas mantidas: 0 de 2. Falsas que ainda abririam conversa: 0 de 3.\n"
    )
    assert set(models) == {"m.onnx"}
