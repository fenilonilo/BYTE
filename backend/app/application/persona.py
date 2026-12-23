"""How the owner wants Byte to sound, from a small file of theirs."""

from __future__ import annotations

import asyncio
import codecs
import stat
import unicodedata
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from app.ports.logger import LoggerPort

MAX_CHARS = 600
READ_BYTES = 4096
READ_TIMEOUT = 1.0
_MARKS = str.maketrans("", "", "<>")


@lru_cache(maxsize=1)
def _parse(path: Path, mtime_ns: int, size: int, max_chars: int) -> str:
    with path.open("rb") as file:
        data = file.read(READ_BYTES)
    # not final: a character cut in half by the read limit is dropped, not an error
    text = codecs.getincrementaldecoder("utf-8-sig")().decode(data)
    kept = "".join(c for c in " ".join(text.split()) if not unicodedata.category(c).startswith("C"))
    plain = " ".join(kept.translate(_MARKS).split())
    if len(plain) <= max_chars:
        return plain
    return plain[: max_chars + 1].rsplit(" ", 1)[0][:max_chars]


def _load(path: Path, max_chars: int) -> str:
    found = path.stat()
    if not stat.S_ISREG(found.st_mode):  # a pipe would hold the reading thread forever
        raise OSError("not a file")
    return _parse(path, found.st_mtime_ns, found.st_size, max_chars)


async def persona_line(
    path: Path | None, max_chars: int = MAX_CHARS, *, log: LoggerPort | None = None
) -> str:
    """One plain line, read again when the file changes; empty when there is none to use."""
    if path is None:
        return ""
    try:
        return await asyncio.wait_for(asyncio.to_thread(_load, path, max_chars), READ_TIMEOUT)
    except FileNotFoundError:
        return ""
    except Exception as exc:  # any shape the file may have: the conversation goes on without it
        if log is not None:
            log.error("persona.read_failed", error=type(exc).__name__)
        return ""
