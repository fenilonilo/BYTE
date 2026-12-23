from __future__ import annotations

import json
import stat
import wave
import zipfile
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import numpy as np
import pytest

from voice.labels import LabelStore
from voice.pack import build, held_out_days, local_day, main
from voice.replay import replay
from voice.session import SessionConfig

if TYPE_CHECKING:
    from pathlib import Path

    from voice.labels import Label

RATE = 16_000


def wav(path: Path, seconds: float, value: int = 900) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(np.full(int(seconds * RATE), value, dtype=np.int16).tobytes())


def clip_name(day: int, index: int, prefix: str = "") -> str:
    at = datetime(2026, 11, 1, 15, tzinfo=UTC) + timedelta(days=day, seconds=index)
    return f"{prefix}{at:%Y%m%dT%H%M%SZ}_0.90.wav"


def recordings(tmp_path: Path, eu: int = 20, nao: int = 10) -> tuple[Path, dict[str, Label]]:
    """Clips spread over ten days; the newest two days are held out."""
    clips = tmp_path / "clips"
    labels: dict[str, Label] = {}
    for i in range(eu):
        labels[clip_name(i % 10, i)] = "eu"
    for i in range(nao):
        labels[clip_name(i % 10, 100 + i, "near/")] = "nao"
    for name in labels:
        wav(clips / name, 10)
    dropped = clip_name(0, 500)
    wav(clips / dropped, 10)
    return clips, {**labels, dropped: "descartar"}


def seconds(archive: zipfile.ZipFile, member: str) -> float:
    with archive.open(member) as raw, wave.open(raw, "rb") as clip:
        return clip.getnframes() / clip.getframerate()


def under(archive: zipfile.ZipFile, folder: str) -> list[str]:
    return [n for n in archive.namelist() if n.startswith(folder) and n.endswith(".wav")]


def test_the_day_is_the_owners_local_day() -> None:
    assert local_day("20261102T025959Z_0.90.wav") == "2026-11-01"
    assert local_day("near/20261102T030000Z_0.90.wav") == "2026-11-02"


@pytest.mark.parametrize(("days", "held"), [(0, 0), (1, 1), (4, 1), (9, 1), (10, 2), (15, 3)])
def test_the_newest_fifth_of_the_days_is_held_out(days: int, held: int) -> None:
    names = [clip_name(day, i) for day in range(days) for i in range(2)]
    newest = {local_day(clip_name(day, 0)) for day in range(days - held, days)}
    assert held_out_days(names) == newest


def test_the_pack_trims_training_clips_and_keeps_test_clips_whole(tmp_path: Path) -> None:
    clips, labels = recordings(tmp_path)
    wav(clips / clip_name(0, 0), 1)  # shorter than the trim: kept as it is
    out = tmp_path / "pack.zip"
    summary = build(clips, labels, None, out)
    with zipfile.ZipFile(out) as archive:
        positives = under(archive, "positivos/")
        negatives = under(archive, "negativos/")
        assert (len(positives), len(negatives)) == (16, 8)
        assert sorted(seconds(archive, n) for n in positives) == [1.0] + [2.2] * 15
        assert {seconds(archive, n) for n in negatives} == {4.0}
        test_clips = under(archive, "teste/")
        assert (len(under(archive, "teste/positivos/")), len(test_clips)) == (4, 6)
        assert {seconds(archive, n) for n in test_clips} == {10.0}
        trained = {n.rsplit("/", 1)[1] for n in positives + negatives}
        assert not trained & {n.rsplit("/", 1)[1] for n in test_clips}
        assert json.loads(archive.read("labels.json")) == labels
        readme = archive.read("LEIA-ME.md").decode()
    assert (summary.positives, summary.negatives) == (16, 8)
    assert (summary.test_positives, summary.test_negatives, summary.missing) == (4, 2, 0)
    for needle in (
        "TaterTotterson/microWakeWord-Trainer-Nvidia-Docker",
        "127.0.0.1:8789:8789",
        "--gpus all",
        "--shm-size=8g",
        "/data/personal_samples/",
        "/data/negative_samples/",
        "voice/training/wakeword_train.py",
        "python -m voice.replay",
        "**não apague**",
        "voice/models/ei_byte.onnx",
        "frontend/models/ei_byte.onnx",
        ".tflite",
    ):
        assert needle in readme
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_the_test_folder_replays_as_it_is(tmp_path: Path) -> None:
    clips, labels = recordings(tmp_path)
    build(clips, labels, None, tmp_path / "pack.zip")
    with zipfile.ZipFile(tmp_path / "pack.zip") as archive:
        archive.extractall(tmp_path / "out")  # our own archive
    test_dir = tmp_path / "out" / "teste"

    class Silent:
        def __call__(self, frame: bytes) -> float:
            return 0.0

        def reset(self) -> None:
            pass

    wanted = json.loads((test_dir / "labels.json").read_text())
    result = replay(test_dir, wanted, Silent, SessionConfig())
    assert (result.total_owner, result.total_false, result.missing) == (4, 2, 0)


def test_october_recordings_join_the_training_folders(tmp_path: Path) -> None:
    clips, labels = recordings(tmp_path)
    october = tmp_path / "data"
    for folder in ("real_positive", "real_negative", "synth_positive", "synth_negative"):
        wav(october / folder / f"{folder}_000.wav", 3)
    build(clips, labels, october, tmp_path / "pack.zip")
    with zipfile.ZipFile(tmp_path / "pack.zip") as archive:
        names = set(archive.namelist())
        assert seconds(archive, "positivos/outubro_real_positive_000.wav") == 3.0
    assert {
        "negativos/outubro_real_negative_000.wav",
        "sinteticos/positivos/outubro_synth_positive_000.wav",
        "sinteticos/negativos/outubro_synth_negative_000.wav",
    } <= names


@pytest.mark.parametrize(
    ("eu", "nao", "said"),
    [(19, 10, '1 "era eu"'), (20, 9, '1 "não era"'), (0, 0, '20 "era eu" e 10')],
)
def test_too_few_labels_refuse_to_build(tmp_path: Path, eu: int, nao: int, said: str) -> None:
    clips, labels = recordings(tmp_path, eu, nao)
    labels[clip_name(3, 900)] = "eu"  # rotated away: does not count
    with pytest.raises(ValueError, match=f"Faltam {said}"):
        build(clips, labels, None, tmp_path / "pack.zip")
    assert list(tmp_path.glob("pack.zip*")) == []


def test_a_wrong_october_folder_fails(tmp_path: Path) -> None:
    clips, labels = recordings(tmp_path)
    with pytest.raises(ValueError, match="outubro"):
        build(clips, labels, tmp_path / "nowhere", tmp_path / "pack.zip")
    assert list(tmp_path.glob("pack.zip*")) == []


def test_the_cli_prints_the_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clips, labels = recordings(tmp_path)
    store = LabelStore(clips / "labels.json")
    for name, label in labels.items():
        store.set(name, label)
    store.set(clip_name(3, 900), "eu")
    out = tmp_path / "pack.zip"
    main(["--clips", str(clips), "--out", str(out)])
    said = capsys.readouterr().out
    assert "16 positivos, 8 negativos" in said
    assert "teste: 4 positivos, 2 negativos" in said
    assert "Gravações marcadas que já não existem: 1" in said
    assert out.is_file()


def test_the_cli_exits_with_the_reason(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="Faltam"):
        main(["--clips", str(tmp_path), "--out", str(tmp_path / "pack.zip")])
