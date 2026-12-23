"""Which recorded wakes would still open a conversation with these wake settings.

python -m voice.replay <clip dir> <labels.json> [--model PATH] [--min-peak X]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from app.ports.logger import LoggerPort
from voice.config import VoiceSettings
from voice.session import SessionConfig, VoiceSession

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping

    from voice.session import Detector, Socket

FRAME_BYTES = 1280 * 2
DEFAULT_MODEL = Path(__file__).resolve().parents[1] / "models" / "ei_byte.onnx"


@dataclass(frozen=True, slots=True)
class ReplayResult:
    kept_owner: int
    total_owner: int
    kept_false: int
    total_false: int
    missing: int = 0  # labelled recordings no longer in the folder


class _SilentLogger(LoggerPort):
    def debug(self, event: str, **fields: object) -> None: ...
    def info(self, event: str, **fields: object) -> None: ...
    def warning(self, event: str, **fields: object) -> None: ...
    def error(self, event: str, **fields: object) -> None: ...


class _SilentSpeaker:
    def play(self, pcm: bytes) -> None: ...
    def busy(self) -> bool:
        return False

    def clear(self) -> int:
        return 0


async def _no_link() -> Socket:
    raise ConnectionError("replay never talks to the server")  # cancelled before it gets here


async def _wakes(pcm: bytes, detector: Detector, config: SessionConfig) -> bool:
    session = VoiceSession(
        detector=detector,
        connect=_no_link,
        speaker=_SilentSpeaker(),
        clock=time.monotonic,
        log=_SilentLogger(),
        config=config,
    )
    woke = False

    async def frames() -> AsyncIterator[bytes]:
        nonlocal woke
        for start in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
            yield pcm[start : start + FRAME_BYTES]
            if session.state != "idle":
                woke = True
                return

    await session.run(frames())
    return woke


def replay(
    directory: Path,
    labels: Mapping[str, str],
    detector_factory: Callable[[], Detector],
    config: SessionConfig,
) -> ReplayResult:
    kept = {"eu": 0, "nao": 0}
    total = {"eu": 0, "nao": 0}
    missing = 0
    for name, label in labels.items():
        if label not in total:  # discarded
            continue
        path = directory / name
        if not path.is_file():  # rotated out of the folder
            missing += 1
            continue
        with wave.open(str(path), "rb") as clip:
            pcm = clip.readframes(clip.getnframes())
        total[label] += 1
        kept[label] += asyncio.run(_wakes(pcm, detector_factory(), config))
    return ReplayResult(kept["eu"], total["eu"], kept["nao"], total["nao"], missing)


def _load_detector(model: str, vad_threshold: float) -> Detector:
    from voice.wake import WakeWord  # noqa: PLC0415 - loads onnxruntime

    return WakeWord(model, vad_threshold)


def main(argv: list[str] | None = None) -> None:
    # the daemon's defaults, read without loading its settings: no token needed here
    defaults = {name: field.default for name, field in VoiceSettings.model_fields.items()}
    parser = argparse.ArgumentParser(prog="python -m voice.replay")
    parser.add_argument("directory", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--model", default=str(DEFAULT_MODEL))
    parser.add_argument("--min-peak", type=float, default=defaults["min_peak"])
    args = parser.parse_args(argv)
    labels = cast("dict[str, str]", json.loads(cast("Path", args.labels).read_text("utf-8")))
    config = SessionConfig(
        threshold=cast("float", defaults["threshold"]),
        patience=cast("int", defaults["patience"]),
        min_peak=cast("float", args.min_peak),
    )
    result = replay(
        cast("Path", args.directory),
        labels,
        lambda: _load_detector(cast("str", args.model), cast("float", defaults["vad_threshold"])),
        config,
    )
    sys.stdout.write(
        f"Chamadas suas mantidas: {result.kept_owner} de {result.total_owner}. "
        f"Falsas que ainda abririam conversa: {result.kept_false} de {result.total_false}. "
        f"Gravações marcadas que não foram encontradas: {result.missing}.\n"
    )


if __name__ == "__main__":
    main()
