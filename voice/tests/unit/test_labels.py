from __future__ import annotations

import os
import stat
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest

from voice.config import ClipSettings
from voice.labels import LabelStore, list_clips

if TYPE_CHECKING:
    from pathlib import Path

A = "20261119T180005Z_0.96.wav"
B = "near/20261120T180005Z_0.55.wav"


def test_no_file_means_no_labels(tmp_path: Path) -> None:
    assert LabelStore(tmp_path / "labels.json").all() == {}


def test_a_label_survives_a_new_store_and_none_removes_it(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    LabelStore(path).set(A, "eu")
    LabelStore(path).set(B, "descartar")
    assert LabelStore(path).all() == {A: "eu", B: "descartar"}
    LabelStore(path).set(A, None)
    LabelStore(path).set("never.wav", None)
    assert LabelStore(path).all() == {B: "descartar"}


def test_the_file_is_private_and_replaced_atomically(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    path.write_text("{}")
    path.chmod(0o644)
    before = path.stat().st_ino
    previous = os.umask(0)
    try:
        LabelStore(path).set(A, "nao")
    finally:
        os.umask(previous)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.stat().st_ino != before
    assert [p.name for p in tmp_path.iterdir()] == ["labels.json"]


def test_a_damaged_file_is_never_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    path.write_text("{broken")
    with pytest.raises(ValueError):
        LabelStore(path).set(A, "eu")
    assert path.read_text() == "{broken"


def test_concurrent_labels_are_not_lost(tmp_path: Path) -> None:
    store = LabelStore(tmp_path / "labels.json")
    names = [f"{i}.wav" for i in range(40)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(store.set, names, ["eu"] * len(names)))
    assert set(store.all()) == set(names)


def test_only_wake_and_near_clips_are_listed_newest_first(tmp_path: Path) -> None:
    for name in (A, B, "command/20261121T000000Z_0.00.wav", "stray.wav", "labels.json"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "20261122T000000Z_0.90.wav").symlink_to(tmp_path / "labels.json")
    assert list_clips(tmp_path) == [B, A]


def test_the_clip_folder_setting_needs_no_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")  # no settings file in reach
    monkeypatch.delenv("BYTE_API_TOKEN", raising=False)
    monkeypatch.delenv("BYTE_VOICE_CLIP_DIR", raising=False)
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path / "state"))
    assert ClipSettings().clip_dir == tmp_path / "state" / "voice_clips"
    monkeypatch.setenv("BYTE_VOICE_CLIP_DIR", str(tmp_path / "other"))
    assert ClipSettings().clip_dir == tmp_path / "other"
