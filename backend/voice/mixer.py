"""The server's own speaker volume: ALSA's Master control through amixer (no PulseAudio here)."""

from __future__ import annotations

import asyncio
import re

CONTROL = "Master"
TIMEOUT_SECONDS = 3.0
_PERCENT = re.compile(r"\[(\d{1,3})%\]")


def parse_percent(text: str) -> int | None:
    """The first `[NN%]` amixer prints for the control, or None."""
    match = _PERCENT.search(text)
    return int(match.group(1)) if match else None


async def mixer_volume(level: int | None = None) -> int | None:
    """Set Master to `level` percent (and unmute) when given; return what it holds, None on failure.

    `-M` maps percent to loudness the way alsamixer does, so 50% sounds like half."""
    args = ("sset", CONTROL, f"{level}%", "unmute") if level is not None else ("sget", CONTROL)
    try:
        proc = await asyncio.create_subprocess_exec(
            "amixer",
            "-M",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return None
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT_SECONDS)
    except TimeoutError:
        proc.kill()
        return None
    return parse_percent(out.decode(errors="replace")) if proc.returncode == 0 else None
