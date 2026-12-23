"""Owner filter: was "Ei Byte" said by the owner? A separate gate, after the wake rules pass.

python -m voice.owner train [--model PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import numpy as np

from voice.config import ClipSettings, VoiceSettings, state_dir
from voice.labels import LabelStore
from voice.pack import held_out_days, local_day, usable
from voice.replay import DEFAULT_MODEL, FRAME_BYTES

if TYPE_CHECKING:
    from collections.abc import Callable

    from numpy.typing import NDArray

    from app.ports.logger import LoggerPort

FEATURES = 16 * 96  # the wake model's input window
MODEL_FILE = "owner.npz"
CHOICE_FILE = "owner_only.json"
LAST_SECOND_FRAMES = 13
ACCEPT_PERCENT = 97
FOLDS = 5
SEED = 0
REGULARISATION = 0.01  # C: 1536 features and a few dozen clips overfit at the default 1


class FeatureDetector(Protocol):
    def __call__(self, frame: bytes) -> float: ...

    def features(self) -> NDArray[np.float32]: ...


def _replace(path: Path, write: Callable[[int], None]) -> None:
    """Write a private file whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # 0600
    try:
        try:
            write(handle)
            os.fsync(handle)
        finally:
            os.close(handle)
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class OwnerModel:
    """Logistic regression on standardised wake features; numpy only at run time."""

    weights: NDArray[np.float64]
    bias: float
    mean: NDArray[np.float64]
    scale: NDArray[np.float64]
    threshold: float

    def score(self, features: NDArray[np.float32]) -> float:
        # explicit: numpy would broadcast a wrong shape, and NaN >= threshold locks the owner out
        if features.shape != self.weights.shape:
            raise ValueError("unexpected features shape")
        z = float(((features - self.mean) / self.scale) @ self.weights) + self.bias
        if not np.isfinite(z):
            raise ValueError("unusable features")
        return float(1 / (1 + np.exp(-min(max(z, -500.0), 500.0))))

    def save(self, path: Path) -> None:
        def write(handle: int) -> None:
            with os.fdopen(handle, "wb", closefd=False) as out:
                np.savez(
                    out,
                    weights=self.weights,
                    bias=self.bias,
                    mean=self.mean,
                    scale=self.scale,
                    threshold=self.threshold,
                )

        _replace(path, write)

    @classmethod
    def load(cls, path: Path, log: LoggerPort) -> OwnerModel | None:
        try:
            with np.load(path, allow_pickle=False) as data:
                arrays = [data[key].astype(np.float64) for key in ("weights", "mean", "scale")]
                bias, threshold = float(data["bias"]), float(data["threshold"])
            if any(a.shape != (FEATURES,) or not np.isfinite(a).all() for a in arrays):
                raise ValueError("wrong shape")
            if not (arrays[2] != 0).all() or not np.isfinite([bias, threshold]).all():
                raise ValueError("unusable values")
        except Exception as exc:  # any bad file: no filter, never a service that will not start
            log.info("voice.owner_unavailable", error=type(exc).__name__)
            return None
        return cls(arrays[0], bias, arrays[1], arrays[2], threshold)


class OwnerGate:
    """The owner's choice, kept on disk. Off unless asked, and open while there is no model."""

    def __init__(self, model: OwnerModel | None, path: Path, log: LoggerPort | None = None) -> None:
        self._model = model
        self._path = path
        self._log = log
        self._wanted = self._read()

    @property
    def enabled(self) -> bool:
        return self._wanted and self.ready

    @property
    def ready(self) -> bool:
        return self._model is not None

    def set(self, on: bool) -> bool:
        """False when the change was not made: no model to turn on, or the disk refused."""
        if on and not self.ready:
            return False

        def write(handle: int) -> None:
            os.write(handle, json.dumps({"on": on}).encode())

        try:
            _replace(self._path, write)
        except OSError as exc:
            self._warn("voice.owner_not_saved", exc)
            return False
        self._wanted = on
        return True

    def allows(self, features: NDArray[np.float32]) -> bool:
        if not self.enabled or self._model is None:
            return True
        return self._model.score(features) >= self._model.threshold

    def _read(self) -> bool:
        try:
            data = json.loads(self._path.read_text("utf-8"))
            return cast("dict[str, object]", data)["on"] is True
        except FileNotFoundError:
            return False
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._warn("voice.owner_choice_unreadable", exc)
            return False

    def _warn(self, event: str, exc: Exception) -> None:
        if self._log is not None:
            self._log.warning(event, error=type(exc).__name__)


@dataclass(frozen=True, slots=True)
class TrainReport:
    """(right, total) of the owner's clips and of everyone else's, out of fold and held out."""

    owner: tuple[int, int]
    others: tuple[int, int]
    test_owner: tuple[int, int]
    test_others: tuple[int, int]


def _samples(path: Path, detector: FeatureDetector, threshold: float) -> list[NDArray[np.float32]]:
    """The features of the last second's wake frames, or of its best frame when none wakes."""
    with wave.open(str(path), "rb") as clip:
        pcm = clip.readframes(clip.getnframes())
    pcm = pcm.ljust(FRAME_BYTES, b"\0")
    starts = range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES)
    first_kept = len(starts) - LAST_SECOND_FRAMES
    scored: list[tuple[float, NDArray[np.float32]]] = []
    for index, start in enumerate(starts):
        score = detector(pcm[start : start + FRAME_BYTES])
        if index >= first_kept:
            scored.append((score, detector.features().copy()))
    woke = [features for score, features in scored if score > threshold]
    return woke or [max(scored, key=lambda pair: pair[0])[1]]


def _fit(rows: list[NDArray[np.float32]], mine: list[bool]) -> OwnerModel:
    from sklearn.linear_model import LogisticRegression  # noqa: PLC0415 - training only
    from sklearn.preprocessing import StandardScaler  # noqa: PLC0415

    data = np.array(rows, dtype=np.float64)
    scaler = StandardScaler().fit(data)
    regression = LogisticRegression(C=REGULARISATION, class_weight="balanced", max_iter=1000)
    regression.fit(scaler.transform(data), np.array(mine))
    return OwnerModel(
        np.asarray(regression.coef_, dtype=np.float64)[0],
        float(np.asarray(regression.intercept_, dtype=np.float64)[0]),
        np.asarray(scaler.mean_, dtype=np.float64),
        np.asarray(scaler.scale_, dtype=np.float64),
        threshold=0.0,
    )


def _out_of_fold(clips: list[list[NDArray[np.float32]]], mine: list[bool]) -> list[float]:
    """Each clip's score from a model that never saw any of its frames."""
    from sklearn.model_selection import StratifiedKFold  # noqa: PLC0415 - training only

    folds = min(FOLDS, sum(mine), len(mine) - sum(mine))
    if folds < 2:  # noqa: PLR2004 - a fold needs something left to fit on
        raise ValueError(
            "Para treinar preciso de gravações suas e de outros em dias diferentes: "
            "os dias mais recentes ficam só para o teste."
        )
    scores = [0.0] * len(clips)
    splitter = StratifiedKFold(folds, shuffle=True, random_state=SEED)
    for fitted, unseen in splitter.split(np.zeros(len(mine)), np.array(mine)):
        rows = [row for i in fitted for row in clips[i]]
        model = _fit(rows, [mine[i] for i in fitted for _ in clips[i]])
        for i in unseen:
            scores[i] = model.score(clips[i][-1])
    return scores


def _right(scores: list[float], threshold: float, mine: bool) -> tuple[int, int]:
    return sum((score >= threshold) == mine for score in scores), len(scores)


def train(
    clips: Path,
    out: Path,
    detector_factory: Callable[[], FeatureDetector],
    threshold: float = 0.5,
) -> TrainReport:
    """Fit from the labelled clips and save, or raise ValueError and write nothing."""
    used = usable(clips, LabelStore(clips / "labels.json").all(), "treinar o filtro")
    held = held_out_days(used)
    clip_samples: list[list[NDArray[np.float32]]] = []
    mine: list[bool] = []
    tests: list[tuple[NDArray[np.float32], bool]] = []
    for name, label in sorted(used.items()):
        samples = _samples(clips / name, detector_factory(), threshold)
        if local_day(name) in held:
            tests.append((samples[-1], label == "eu"))
        else:
            clip_samples.append(samples)
            mine.append(label == "eu")
    # a clip counts once, by its last sample: the frame the gate would have been asked about
    unseen = _out_of_fold(clip_samples, mine)
    owner = [s for s, is_owner in zip(unseen, mine, strict=True) if is_owner]
    others = [s for s, is_owner in zip(unseen, mine, strict=True) if not is_owner]
    needed = (ACCEPT_PERCENT * len(owner) + 99) // 100
    accept = sorted(owner, reverse=True)[needed - 1]
    final = _fit(
        [row for samples in clip_samples for row in samples],
        [m for samples, m in zip(clip_samples, mine, strict=True) for _ in samples],
    )
    model = OwnerModel(final.weights, final.bias, final.mean, final.scale, accept)
    model.save(out)
    return TrainReport(
        owner=_right(owner, accept, mine=True),
        others=_right(others, accept, mine=False),
        test_owner=_right([model.score(f) for f, m in tests if m], accept, mine=True),
        test_others=_right([model.score(f) for f, m in tests if not m], accept, mine=False),
    )


def _load_detector(model: str, vad_threshold: float) -> FeatureDetector:
    from voice.wake import WakeWord  # noqa: PLC0415 - loads onnxruntime

    return WakeWord(model, vad_threshold)


def main(argv: list[str] | None = None) -> None:
    defaults = {name: field.default for name, field in VoiceSettings.model_fields.items()}
    parser = argparse.ArgumentParser(prog="python -m voice.owner")
    parser.add_argument("command", choices=["train"])
    parser.add_argument("--model", default=str(DEFAULT_MODEL))
    args = parser.parse_args(argv)
    try:
        done = train(
            ClipSettings().clip_dir,
            state_dir() / MODEL_FILE,
            lambda: _load_detector(
                cast("str", args.model), cast("float", defaults["vad_threshold"])
            ),
            cast("float", defaults["threshold"]),
        )
    except ImportError:
        sys.exit("Falta o scikit-learn neste ambiente (veja docs/VOICE.md).")
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))

    def line(mine: tuple[int, int], others: tuple[int, int]) -> str:
        return (
            f"suas reconhecidas {mine[0]} de {mine[1]}, "
            f"de outros recusadas {others[0]} de {others[1]}"
        )

    sys.stdout.write(
        f"Filtro treinado e salvo em {state_dir() / MODEL_FILE}.\n"
        f"No treino: {line(done.owner, done.others)}.\n"
        f"No teste (dias mais recentes): {line(done.test_owner, done.test_others)}.\n"
        "Se o teste reconheceu menos de 9 em cada 10 chamadas suas, deixe o filtro desligado.\n"
        "Reinicie o byte-voice para usar.\n"
    )


if __name__ == "__main__":
    main()
