"""Wakes, near misses and commands, kept on this machine to train and check the wake word."""

from __future__ import annotations

import wave
from typing import TYPE_CHECKING, Literal, get_args

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime
    from pathlib import Path

    from app.ports.logger import LoggerPort

MIC_RATE = 16_000
ClipKind = Literal["wake", "near", "command"]


class ClipStore:
    """Writes private PCM16 mono 16 kHz WAV files and keeps the newest `keep` of each kind.

    Wakes stay in the root folder; the other kinds have a subfolder each.
    """

    def __init__(
        self, directory: Path, *, keep: int, log: LoggerPort, now: Callable[[], datetime]
    ) -> None:
        self._keep = keep
        self._log = log
        self._now = now
        self._dir: Path | None = directory
        try:
            directory.mkdir(parents=True, exist_ok=True)
            directory.chmod(0o700)  # mkdir's mode is subject to the umask
        except OSError as exc:  # a read-only disk must not stop the wake word
            self._disable(exc)
            return
        for kind in get_args(ClipKind):
            self._make_private(self._folder(directory, kind))

    def save(self, pcm: bytes, score: float, kind: ClipKind = "wake") -> str | None:
        """Store one clip; return its path under the clip folder, or None when nothing was saved."""
        if self._dir is None:
            return None
        name = f"{self._now():%Y%m%dT%H%M%SZ}_{score:.2f}.wav"
        folder = self._folder(self._dir, kind)
        try:
            folder.mkdir(exist_ok=True)
            folder.chmod(0o700)
            (folder / name).touch(mode=0o600)  # private from the first byte
            with wave.open(str(folder / name), "wb") as clip:
                clip.setnchannels(1)
                clip.setsampwidth(2)
                clip.setframerate(MIC_RATE)
                clip.writeframes(pcm)
            for old in sorted(folder.glob("*.wav"))[: -self._keep]:
                old.unlink(missing_ok=True)
        except OSError as exc:
            self._log.warning("voice.clip_failed", error=type(exc).__name__)
            return None
        return (folder / name).relative_to(self._dir).as_posix()

    @staticmethod
    def _folder(root: Path, kind: ClipKind) -> Path:
        return root if kind == "wake" else root / kind

    def _make_private(self, folder: Path) -> None:
        """Fix what an earlier version left readable by others."""
        try:
            if folder.is_dir():
                folder.chmod(0o700)
                for clip in folder.glob("*.wav"):
                    clip.chmod(0o600)
        except OSError as exc:
            self._log.warning("voice.clip_failed", error=type(exc).__name__)

    def _disable(self, exc: OSError) -> None:
        self._dir = None
        self._log.warning("voice.clips_disabled", error=type(exc).__name__)
