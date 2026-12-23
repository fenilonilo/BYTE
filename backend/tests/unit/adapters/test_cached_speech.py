from __future__ import annotations

import asyncio
import os
import stat
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.cached_speech import CachedSpeech
from app.adapters.memory.silent_speech import SilentSpeech
from app.domain.exceptions import SpeechError
from app.ports.speech import SpeechPort
from tests.contracts.speech_contract import SpeechContract
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
TEXT = "pagar a luz"


class Voice(SpeechPort):
    def __init__(self, audio: bytes = b"aa") -> None:
        self.audio = audio
        self.fail = False
        self.hang = False
        self.calls = 0

    async def synthesize(self, text: str) -> bytes:
        self.calls += 1
        if self.hang:
            await asyncio.Event().wait()
        if self.fail:
            raise SpeechError("boom")
        return self.audio


class Harness:
    def __init__(self, folder: Path, *, max_files: int = 300) -> None:
        self.folder = folder / "speech"
        self.primary = Voice(b"gg")
        self.fallback = Voice(b"pp")
        self.log = RecordingLogger()
        self.now = NOW
        self.seconds = 0.0
        self.max_files = max_files
        self.speech = self.build(self.primary)

    def build(self, primary: SpeechPort | None, voice: str = "Charon") -> CachedSpeech:
        return CachedSpeech(
            primary,
            self.fallback,
            self.folder,
            voice=voice,
            model="tts",
            log=self.log,
            clock=lambda: self.now,
            monotonic=lambda: self.seconds,
            timeout=0.05,
            max_files=self.max_files,
        )

    def files(self) -> list[Path]:
        return sorted(self.folder.glob("*"))

    def voices(self) -> list[object]:
        return [f["voice"] for _, name, f in self.log.events if name == "speech.spoke"]


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


class TestCachedContract(SpeechContract):
    @pytest.fixture(autouse=True)
    def _folder(self, tmp_path: Path) -> None:
        self.folder = tmp_path

    def make(self) -> SpeechPort:
        return Harness(self.folder).speech


class TestSilentContract(SpeechContract):
    def make(self) -> SpeechPort:
        return SilentSpeech()


async def test_a_cached_text_costs_no_call(h: Harness) -> None:
    assert await h.speech.synthesize(TEXT) == b"gg"
    assert await h.speech.synthesize(TEXT) == b"gg"
    assert h.primary.calls == 1
    assert h.voices() == ["primary", "cache"]


async def test_files_are_private_and_named_by_hash_only(h: Harness) -> None:
    await h.speech.synthesize(TEXT)
    (file,) = h.files()
    assert len(file.stem) == 64 and "luz" not in file.name
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(h.folder.stat().st_mode) == 0o700
    assert TEXT not in repr(h.log.events)


async def test_another_voice_renders_again(h: Harness) -> None:
    await h.speech.synthesize(TEXT)
    await h.build(h.primary, "Kore").synthesize(TEXT)
    assert h.primary.calls == 2


async def test_without_a_network_voice_only_cache_or_fallback(h: Harness) -> None:
    offline = h.build(None)
    assert await offline.synthesize(TEXT) == b"pp"
    assert h.files() == []  # the fallback is never cached
    await h.speech.synthesize(TEXT)
    assert await offline.synthesize(TEXT) == b"gg"
    assert h.primary.calls == 1


@pytest.mark.parametrize("broken", ["slow", "failing", "empty", "odd"])
async def test_a_bad_primary_falls_back_and_stores_nothing(h: Harness, broken: str) -> None:
    h.primary.hang = broken == "slow"
    h.primary.fail = broken == "failing"
    h.primary.audio = {"empty": b"", "odd": b"g"}.get(broken, b"gg")
    assert await h.speech.synthesize(TEXT) == b"pp"
    assert h.files() == []
    assert h.voices() == ["fallback"]
    ((_, _, failure),) = [e for e in h.log.events if e[1] == "speech.primary_failed"]
    expected = {"slow": "TimeoutError", "failing": "SpeechError"}.get(broken, "ValueError")
    assert failure == {"error": expected}


async def test_after_a_failure_the_primary_rests_a_minute(h: Harness) -> None:
    h.primary.fail = True
    await h.speech.synthesize("um")
    await h.speech.synthesize("dois")
    assert h.primary.calls == 1
    h.seconds = 61
    await h.speech.synthesize("três")
    assert h.primary.calls == 2


async def test_three_failures_in_a_row_rest_it_ten_minutes(h: Harness) -> None:
    h.primary.fail = True
    for attempt in range(3):
        h.seconds = attempt * 61
        await h.speech.synthesize(TEXT)
    third = h.seconds
    h.seconds = third + 599
    await h.speech.synthesize(TEXT)
    assert h.primary.calls == 3
    h.primary.fail = False
    h.seconds = third + 601
    assert await h.speech.synthesize(TEXT) == b"gg"


async def test_a_success_starts_the_count_again(h: Harness) -> None:
    for attempt, fail in enumerate((True, True, False, True)):
        h.seconds = attempt * 61
        h.primary.fail = fail
        await h.speech.synthesize(f"texto {attempt}")
    h.seconds += 61
    h.primary.fail = False
    assert await h.speech.synthesize("outro") == b"gg"


@pytest.mark.parametrize("content", [b"", b"x", b"xx" * 6_000_000])
async def test_a_broken_file_is_rendered_again(h: Harness, content: bytes) -> None:
    await h.speech.synthesize(TEXT)
    (file,) = h.files()
    file.write_bytes(content)
    assert await h.speech.synthesize(TEXT) == b"gg"
    assert h.primary.calls == 2
    assert file.read_bytes() == b"gg"


async def test_nothing_is_served_after_seven_days(h: Harness) -> None:
    await h.speech.synthesize(TEXT)
    h.now = NOW + timedelta(days=7, seconds=1)
    await h.speech.synthesize(TEXT)
    assert h.primary.calls == 2


async def test_storing_removes_the_old_and_then_the_oldest(tmp_path: Path) -> None:
    h = Harness(tmp_path, max_files=2)
    await h.speech.synthesize("velho")
    (stale,) = h.files()
    leftover = h.folder / "leftover.tmp"
    leftover.write_bytes(b"x")
    for file in (stale, leftover):
        os.utime(file, (NOW.timestamp(), NOW.timestamp()))
    h.now = NOW + timedelta(days=8)
    names: list[Path] = []
    for index, text in enumerate(("um", "dois", "três")):
        h.now += timedelta(seconds=index)
        before = set(h.files())
        await h.speech.synthesize(text)
        names.extend(set(h.files()) - before)
    assert h.files() == sorted(names[1:])


async def test_the_same_text_twice_at_once_leaves_one_whole_file(h: Harness) -> None:
    await asyncio.gather(*(h.speech.synthesize(TEXT) for _ in range(8)))
    (file,) = h.files()
    assert file.read_bytes() == b"gg"


async def test_a_folder_that_cannot_be_used_still_speaks(h: Harness) -> None:
    h.folder.write_text("not a folder", encoding="utf-8")
    assert await h.speech.synthesize(TEXT) == b"gg"
    assert "speech.cache_failed" in h.log.names()
