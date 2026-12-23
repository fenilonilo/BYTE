from __future__ import annotations

import os
import stat
import wave
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from tests.fakes.logger import RecordingLogger
from voice.clips import ClipStore

if TYPE_CHECKING:
    from pathlib import Path

    from voice.clips import ClipKind

PCM = b"\x01\x00" * 16_000  # one second at 16 kHz


def at(second: int) -> datetime:
    return datetime(2026, 11, 19, 18, 0, second, tzinfo=UTC)


def test_a_clip_is_a_16k_mono_wav_named_by_time_and_score(tmp_path: Path) -> None:
    store = ClipStore(tmp_path / "clips", keep=10, log=RecordingLogger(), now=lambda: at(5))
    name = store.save(PCM, 0.734)
    assert name == "20261119T180005Z_0.73.wav"
    with wave.open(str(tmp_path / "clips" / name), "rb") as clip:
        assert (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) == (1, 2, 16_000)
        assert clip.readframes(clip.getnframes()) == PCM


def test_only_the_newest_clips_are_kept(tmp_path: Path) -> None:
    seconds = iter(range(5))
    store = ClipStore(tmp_path, keep=2, log=RecordingLogger(), now=lambda: at(next(seconds)))
    for _ in range(5):
        store.save(PCM, 0.9)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "20261119T180003Z_0.90.wav",
        "20261119T180004Z_0.90.wav",
    ]


def test_an_unwritable_directory_disables_clips_without_raising(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    log = RecordingLogger()
    store = ClipStore(blocker / "clips", keep=10, log=log, now=lambda: at(0))
    assert store.save(PCM, 0.9) is None
    assert "voice.clips_disabled" in log.names()


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize("kind", ["near", "command"])
def test_other_kinds_go_to_their_own_folder(tmp_path: Path, kind: ClipKind) -> None:
    store = ClipStore(tmp_path, keep=10, log=RecordingLogger(), now=lambda: at(5))
    assert store.save(PCM, 0.0, kind) == f"{kind}/20261119T180005Z_0.00.wav"
    assert (tmp_path / kind / "20261119T180005Z_0.00.wav").is_file()


def test_each_kind_keeps_its_own_newest_clips(tmp_path: Path) -> None:
    seconds = iter(range(5))
    store = ClipStore(tmp_path, keep=1, log=RecordingLogger(), now=lambda: at(next(seconds)))
    kinds: list[ClipKind] = ["wake", "near", "command", "near", "near"]
    for kind in kinds:
        store.save(PCM, 0.5, kind)
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.wav")) == [
        "20261119T180000Z_0.50.wav",
        "command/20261119T180002Z_0.50.wav",
        "near/20261119T180004Z_0.50.wav",
    ]


def test_folders_and_files_are_private_even_with_a_loose_umask(tmp_path: Path) -> None:
    previous = os.umask(0)
    try:
        store = ClipStore(tmp_path / "clips", keep=10, log=RecordingLogger(), now=lambda: at(0))
        names = [store.save(PCM, 0.5), store.save(PCM, 0.5, "near")]
    finally:
        os.umask(previous)
    root = tmp_path / "clips"
    assert [mode(root), mode(root / "near")] == [0o700, 0o700]
    assert [mode(root / str(name)) for name in names] == [0o600, 0o600]


def test_existing_clips_are_made_private_at_start(tmp_path: Path) -> None:
    near = tmp_path / "near"
    near.mkdir()
    old = [tmp_path / "old.wav", near / "old.wav"]
    for path in old:
        path.write_bytes(b"x")
        path.chmod(0o644)
    tmp_path.chmod(0o755)
    near.chmod(0o755)
    ClipStore(tmp_path, keep=10, log=RecordingLogger(), now=lambda: at(0))
    assert [mode(tmp_path), mode(near)] == [0o700, 0o700]
    assert [mode(p) for p in old] == [0o600, 0o600]


def test_a_broken_near_folder_leaves_wakes_working(tmp_path: Path) -> None:
    (tmp_path / "near").write_text("not a directory")
    log = RecordingLogger()
    store = ClipStore(tmp_path, keep=10, log=log, now=lambda: at(0))
    assert store.save(PCM, 0.5, "near") is None
    assert "voice.clip_failed" in log.names()
    assert store.save(PCM, 0.9) == "20261119T180000Z_0.90.wav"
