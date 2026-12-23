from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from app.domain.exceptions import SpeechError
from app.ports.speech import SpeechPort

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from app.ports.logger import LoggerPort

MAX_AGE = timedelta(days=7)
MAX_BYTES = 10_000_000  # about three and a half minutes of speech
PAUSE_SECONDS = 60.0  # after any failure: what else is due now does not wait the timeout too
REST_SECONDS = 600.0
FAILURES_BEFORE_REST = 3


class CachedSpeech(SpeechPort):
    """A network voice kept on disk, with a local one for when it is slow or fails.

    Without `primary` it only reads the cache: for what must be said at once, like an alarm."""

    def __init__(
        self,
        primary: SpeechPort | None,
        fallback: SpeechPort,
        directory: Path,
        *,
        voice: str,
        model: str,
        log: LoggerPort,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float] = time.monotonic,
        timeout: float = 4.0,  # of the network voice only
        max_files: int = 300,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._dir = directory
        self._key = f"{voice}\0{model}\0"
        self._log = log
        self._clock = clock
        self._monotonic = monotonic
        self._timeout = timeout
        self._max_files = max_files
        self._failures = 0
        self._resting_until = 0.0

    async def synthesize(self, text: str) -> bytes:
        started = self._monotonic()
        name = hashlib.sha256(f"{self._key}{text}".encode()).hexdigest()
        path = self._dir / f"{name}.pcm"
        voice = "cache"
        audio = await self._cached(path)
        if audio is None:
            voice, audio = "primary", await self._render(text)
            if audio is not None:
                await self._store(path, audio)
        if audio is None:
            voice, audio = "fallback", await self._fallback.synthesize(text)
        ms = round((self._monotonic() - started) * 1000)
        self._log.info("speech.spoke", voice=voice, ms=ms)
        return audio

    async def _render(self, text: str) -> bytes | None:
        if self._primary is None or self._monotonic() < self._resting_until:
            return None
        try:
            audio = await asyncio.wait_for(self._primary.synthesize(text), self._timeout)
            if not _usable(len(audio)):
                raise ValueError("unusable audio")
        except Exception as exc:  # whatever it was, the local voice speaks
            self._failures += 1
            rest = REST_SECONDS if self._failures >= FAILURES_BEFORE_REST else PAUSE_SECONDS
            self._resting_until = self._monotonic() + rest
            self._log.warning("speech.primary_failed", error=_kind(exc))
            return None
        self._failures = 0
        return audio

    async def _cached(self, path: Path) -> bytes | None:
        try:
            return await asyncio.to_thread(self._read, path)
        except FileNotFoundError:
            return None
        except OSError as exc:
            self._log.warning("speech.cache_failed", error=type(exc).__name__)
            return None

    async def _store(self, path: Path, audio: bytes) -> None:
        try:
            await asyncio.to_thread(self._write, path, audio)
        except OSError as exc:  # the speech is rendered: a full disk does not lose it
            self._log.warning("speech.cache_failed", error=type(exc).__name__)

    def _expired(self, modified: float) -> bool:
        return self._clock().timestamp() - modified > MAX_AGE.total_seconds()

    def _read(self, path: Path) -> bytes | None:
        info = path.stat()
        if _usable(info.st_size) and not self._expired(info.st_mtime):
            return path.read_bytes()
        path.unlink(missing_ok=True)
        return None

    def _write(self, path: Path, audio: bytes) -> None:
        self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._dir.chmod(0o700)
        fd, temporary = tempfile.mkstemp(dir=self._dir, suffix=".tmp")  # 0600
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(audio)
            now = self._clock().timestamp()
            os.utime(temporary, (now, now))
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._prune()

    def _prune(self) -> None:
        kept: list[tuple[float, Path]] = []
        for file in (*self._dir.glob("*.pcm"), *self._dir.glob("*.tmp")):
            with contextlib.suppress(FileNotFoundError):  # another render got there first
                modified = file.stat().st_mtime
                if self._expired(modified):
                    file.unlink()
                elif file.suffix == ".pcm":
                    kept.append((modified, file))
        for _, file in sorted(kept)[: -self._max_files]:
            file.unlink(missing_ok=True)


def _kind(exc: Exception) -> str:
    # the adapter wraps the vendor's error; a timeout's own cause is only the cancellation
    cause = exc.__cause__ if isinstance(exc, SpeechError) else None
    return type(cause or exc).__name__


def _usable(size: int) -> bool:
    return 0 < size <= MAX_BYTES and size % 2 == 0
