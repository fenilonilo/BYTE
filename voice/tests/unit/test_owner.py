from __future__ import annotations

import json
import stat
import wave
from typing import TYPE_CHECKING

import numpy as np
import pytest

from tests.fakes.logger import RecordingLogger
from voice import owner as owner_module
from voice.owner import FEATURES, OwnerGate, OwnerModel, main, train

if TYPE_CHECKING:
    from pathlib import Path

    from numpy.typing import NDArray

OWNER, OTHER = 1000, -1000  # the fake detector reads who is talking from the sample value


def features(value: float) -> NDArray[np.float32]:
    return np.full(FEATURES, value / 1000, dtype=np.float32)


def model(threshold: float = 0.5) -> OwnerModel:
    """Accepts positive features, refuses negative ones."""
    ones = np.ones(FEATURES)
    return OwnerModel(ones / FEATURES * 10, 0.0, ones * 0, ones, threshold)


def test_score_tells_the_two_apart() -> None:
    assert model().score(features(OWNER)) > 0.9
    assert model().score(features(OTHER)) < 0.1


@pytest.mark.parametrize("wrong", [np.ones(1), np.ones(FEATURES + 1), np.full(FEATURES, np.nan)])
def test_score_refuses_to_guess(wrong: NDArray[np.float64]) -> None:
    with pytest.raises(ValueError, match="features"):
        model().score(wrong.astype(np.float32))


def test_a_saved_model_loads_back_private(tmp_path: Path) -> None:
    path = tmp_path / "state" / "owner.npz"
    model(0.25).save(path)
    loaded = OwnerModel.load(path, RecordingLogger())
    assert loaded is not None
    assert loaded.threshold == 0.25
    assert loaded.score(features(OWNER)) == model().score(features(OWNER))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in path.parent.iterdir()] == ["owner.npz"]


def _damaged(path: Path) -> None:
    path.write_bytes(b"not a zip")


def _short(path: Path) -> None:
    np.savez(path, weights=np.ones(3), bias=0.0, mean=np.ones(3), scale=np.ones(3), threshold=0.5)


def _zero_scale(path: Path) -> None:
    ones = np.ones(FEATURES)
    np.savez(path, weights=ones, bias=0.0, mean=ones, scale=ones * 0, threshold=0.5)


def _pickled(path: Path) -> None:
    np.savez(path, weights=np.array([object()]), bias=0, mean=0, scale=1, threshold=0)


@pytest.mark.parametrize("damage", [None, _damaged, _short, _zero_scale, _pickled])
def test_a_bad_or_missing_model_is_no_model(tmp_path: Path, damage: object) -> None:
    path = tmp_path / "owner.npz"
    if callable(damage):
        damage(path)
    log = RecordingLogger()
    assert OwnerModel.load(path, log) is None
    assert log.names() == ["voice.owner_unavailable"]


def test_the_gate_is_off_until_asked(tmp_path: Path) -> None:
    gate = OwnerGate(model(), tmp_path / "owner_only.json")
    assert (gate.enabled, gate.ready) == (False, True)
    assert gate.allows(features(OTHER))


def test_on_it_blocks_a_low_score_and_the_choice_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "state" / "owner_only.json"
    assert OwnerGate(model(), path).set(True)
    gate = OwnerGate(model(), path)
    assert gate.enabled
    assert not gate.allows(features(OTHER))
    assert gate.allows(features(OWNER))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert gate.set(False)
    assert not OwnerGate(model(), path).enabled


def test_without_a_model_it_refuses_to_turn_on_and_lets_everyone_in(tmp_path: Path) -> None:
    path = tmp_path / "owner_only.json"
    gate = OwnerGate(None, path)
    assert not gate.set(True)
    assert (gate.enabled, gate.ready) == (False, False)
    assert gate.set(False)
    path.write_text('{"on": true}')  # the model was removed after it was turned on
    gate = OwnerGate(None, path)
    assert not gate.enabled
    assert gate.allows(features(OTHER))


@pytest.mark.parametrize("text", ["{", "[]", '{"on": "yes"}'])
def test_a_damaged_choice_means_off(tmp_path: Path, text: str) -> None:
    path = tmp_path / "owner_only.json"
    path.write_text(text)
    assert not OwnerGate(model(), path, RecordingLogger()).enabled


def test_a_choice_that_cannot_be_written_is_not_claimed(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    log = RecordingLogger()
    gate = OwnerGate(model(), blocker / "owner_only.json", log)
    assert not gate.set(True)
    assert not gate.enabled
    assert "voice.owner_not_saved" in log.names()


class Detector:
    """Scores over the threshold on loud frames; its features say whose voice the last one was."""

    made = 0

    def __init__(self) -> None:
        Detector.made += 1
        self._last = 0

    def __call__(self, frame: bytes) -> float:
        self._last = int(np.frombuffer(frame, dtype=np.int16)[0])
        return 0.9 if self._last else 0.0

    def features(self) -> NDArray[np.float32]:
        noise = np.random.default_rng(self.made).normal(0, 0.05, FEATURES)
        return features(self._last) + noise.astype(np.float32)

    def reset(self) -> None: ...


def record(clips: Path, day: int, index: int, value: int) -> str:
    name = f"202612{day:02d}T1200{index:02d}Z_0.90.wav"
    silence = np.zeros(1280 * 20, dtype=np.int16)
    voice = np.full(1280 * 3, value, dtype=np.int16)
    with wave.open(str(clips / name), "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(16_000)
        clip.writeframes(silence.tobytes() + voice.tobytes())
    return name


def recordings(clips: Path, days: range, mine: int, others: int) -> None:
    clips.mkdir(exist_ok=True)
    labels = {}
    for index in range(mine):
        labels[record(clips, days[index % len(days)], index, OWNER)] = "eu"
    for index in range(others):
        labels[record(clips, days[index % len(days)], 30 + index, OTHER)] = "nao"
    (clips / "labels.json").write_text(json.dumps(labels))


class NoisyDetector(Detector):
    """A faint sign of the speaker under noise of its own in every clip: easy to memorise."""

    def features(self) -> NDArray[np.float32]:
        noise = np.random.default_rng(self.made).normal(0, 1, FEATURES).astype(np.float32)
        return features(self._last) * 0.12 + noise


def test_the_threshold_comes_from_clips_the_model_has_not_seen(tmp_path: Path) -> None:
    recordings(tmp_path, range(1, 11), mine=30, others=20)
    Detector.made = 0
    report = train(tmp_path, tmp_path / "owner.npz", NoisyDetector)
    model = OwnerModel.load(tmp_path / "owner.npz", RecordingLogger())
    assert model is not None
    # train reads the clips in name order and makes one detector each, so their noise repeats
    scores: dict[tuple[bool, bool], list[float]] = {}
    for number, name in enumerate(sorted(json.loads((tmp_path / "labels.json").read_text())), 1):
        detector = NoisyDetector()
        detector.made = number
        detector(np.full(1280, OWNER if int(name[13:15]) < 30 else OTHER, np.int16).tobytes())
        key = int(name[6:8]) > 8, int(name[13:15]) < 30
        scores.setdefault(key, []).append(model.score(detector.features()))
    fitted = min(scores[False, True])  # 97% of the 24 the saved model was fitted on
    refused_by_fitted = sum(s < fitted for s in scores[True, True])
    assert refused_by_fitted >= 3  # of 6: the trap
    assert report.test_owner == (6, 6)
    assert model.threshold < fitted


def test_the_frames_of_a_clip_stay_in_one_fold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Marked(Detector):
        def features(self) -> NDArray[np.float32]:
            marked = super().features()
            marked[0] = self.made
            return marked

    fits: list[list[int]] = []
    real = owner_module._fit  # pyright: ignore[reportPrivateUsage]

    def spy(rows: list[NDArray[np.float32]], mine: list[bool]) -> OwnerModel:
        fits.append([int(row[0]) for row in rows])
        return real(rows, mine)

    monkeypatch.setattr("voice.owner._fit", spy)
    recordings(tmp_path, range(1, 11), mine=30, others=20)
    Detector.made = 0
    train(tmp_path, tmp_path / "owner.npz", Marked)

    *folds, final = fits
    assert len(folds) == 5
    assert len(set(final)) == 40  # every training clip, three frames each
    assert all(ids.count(clip) == 3 for ids in fits for clip in set(ids))
    left_out = [set(final) - set(ids) for ids in folds]
    assert sum(map(len, left_out)) == 40  # each clip is scored by exactly one fold
    assert set().union(*left_out) == set(final)


def test_one_training_clip_of_a_class_is_not_enough(tmp_path: Path) -> None:
    recordings(tmp_path, range(1, 11), mine=20, others=0)
    labels = json.loads((tmp_path / "labels.json").read_text())
    for index in range(10):
        labels[record(tmp_path, 1 if index == 0 else 10, 30 + index, OTHER)] = "nao"
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    with pytest.raises(ValueError, match="dias diferentes"):
        train(tmp_path, tmp_path / "owner.npz", Detector)


def test_training_holds_out_the_newest_days_and_reports_them(tmp_path: Path) -> None:
    recordings(tmp_path, range(1, 11), mine=30, others=20)
    Detector.made = 0
    report = train(tmp_path, tmp_path / "owner.npz", Detector)
    assert Detector.made == 50  # a fresh one per clip
    assert (report.owner, report.others) == ((24, 24), (16, 16))  # days 1-8
    assert (report.test_owner, report.test_others) == ((6, 6), (4, 4))  # days 9 and 10
    loaded = OwnerModel.load(tmp_path / "owner.npz", RecordingLogger())
    assert loaded is not None
    assert loaded.score(features(OWNER)) >= loaded.threshold > loaded.score(features(OTHER))


@pytest.mark.parametrize(
    ("days", "mine", "others", "message"),
    [
        (range(1, 11), 19, 10, 'Faltam 1 "era eu"'),
        (range(1, 11), 20, 9, 'Faltam 1 "não era"'),
        (range(1, 2), 20, 10, "dias diferentes"),  # one day: everything would be held out
    ],
)
def test_too_little_to_learn_from_writes_no_file(
    tmp_path: Path, days: range, mine: int, others: int, message: str
) -> None:
    recordings(tmp_path, days, mine, others)
    with pytest.raises(ValueError, match=message):
        train(tmp_path, tmp_path / "owner.npz", Detector)
    assert not (tmp_path / "owner.npz").exists()


def test_the_command_says_how_many_it_got_right(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    recordings(tmp_path / "voice_clips", range(1, 11), mine=30, others=20)
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))

    def load(_model: str, _vad: float) -> Detector:
        return Detector()

    monkeypatch.setattr("voice.owner._load_detector", load)
    main(["train"])
    said = capsys.readouterr().out
    assert "suas reconhecidas 6 de 6" in said
    assert "de outros recusadas 4 de 4" in said
    assert "menos de 9 em cada 10" in said
    assert (tmp_path / "owner.npz").is_file()


def test_the_command_exits_with_the_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    with pytest.raises(SystemExit, match="Faltam"):
        main(["train"])
