from __future__ import annotations

import stat
from typing import TYPE_CHECKING

import pytest

from voice.mixer import mixer_volume, parse_percent

if TYPE_CHECKING:
    from pathlib import Path

AMIXER_OUT = """Simple mixer control 'Master',0
  Capabilities: pvolume pvolume-joined pswitch pswitch-joined
  Playback channels: Mono
  Limits: Playback 0 - 87
  Mono: Playback 70 [80%] [-12.75dB] [on]
"""


@pytest.mark.unit
def test_parse_percent_reads_the_first_level() -> None:
    assert parse_percent(AMIXER_OUT) == 80
    assert parse_percent("amixer: Unable to find simple control 'Master',0") is None


def fake_amixer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, code: int = 0) -> Path:
    """A real `amixer` on PATH that records its arguments and prints the sample output."""
    calls = tmp_path / "calls"
    script = tmp_path / "amixer"
    script.write_text(f'#!/bin/sh\necho "$@" >> {calls}\ncat <<OUT\n{AMIXER_OUT}OUT\nexit {code}\n')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")  # ours first; the script needs cat
    return calls


@pytest.mark.unit
async def test_mixer_sets_unmutes_and_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_amixer(tmp_path, monkeypatch)
    assert await mixer_volume(80) == 80
    assert await mixer_volume() == 80
    assert calls.read_text().splitlines() == ["-M sset Master 80% unmute", "-M sget Master"]


@pytest.mark.unit
async def test_mixer_failure_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_amixer(tmp_path, monkeypatch, code=1)
    assert await mixer_volume(50) is None
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert await mixer_volume(50) is None
