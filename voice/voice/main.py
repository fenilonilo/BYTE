"""Voice daemon: local wake word, then a live conversation over WS /live.

python -m voice.main
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import websockets

from app.adapters.logging.structlog_logger import StructlogLogger, configure_logging
from app.domain.exceptions import ConfigError
from voice.audio import Speaker, microphone_frames
from voice.clips import ClipStore
from voice.config import load_voice_settings, state_dir
from voice.mixer import mixer_volume
from voice.notifications import Notifier
from voice.owner import CHOICE_FILE, MODEL_FILE, OwnerGate, OwnerModel
from voice.session import SessionConfig, VoiceSession
from voice.speech import load_gauge
from voice.wake import WakeWord

if TYPE_CHECKING:
    from voice.session import Socket

# a notice is one frame, up to a minute of speech (2,880,000 bytes); the library stops at 1 MiB
MAX_NOTICE_BYTES = 3 * 1024 * 1024


async def connect_notifications(url: str, headers: dict[str, str]) -> Socket:
    return await websockets.connect(url, additional_headers=headers, max_size=MAX_NOTICE_BYTES)


async def run() -> None:
    settings = load_voice_settings()
    configure_logging(settings.log_level, json=False)  # journald keeps stdout
    headers = {"Authorization": f"Bearer {settings.api_token.get_secret_value()}"}

    # the notifications route sits next to /live under the same prefix
    notify_url = settings.url.rsplit("/", 1)[0] + "/ws/notifications"

    async def connect() -> Socket:
        return await websockets.connect(settings.url, additional_headers=headers)

    async def connect_notify() -> Socket:
        return await connect_notifications(notify_url, headers)

    with Speaker(settings.output_device) as speaker:
        log = StructlogLogger()
        session: VoiceSession | None = None
        owner = OwnerGate(
            OwnerModel.load(state_dir() / MODEL_FILE, log), state_dir() / CHOICE_FILE, log
        )

        def listen() -> None:
            if session is not None:
                session.listen()

        notifier = Notifier(
            connect=connect_notify,
            speaker=speaker,
            log=log,
            idle=lambda: session is not None and session.state == "idle",
            clock=time.monotonic,
            mixer=mixer_volume,
            owner=owner,
            listen=listen,
        )
        clips = ClipStore(
            settings.clip_dir, keep=settings.clip_keep, log=log, now=lambda: datetime.now(UTC)
        )
        wake_word = WakeWord(settings.wake_model, settings.vad_threshold)
        session = VoiceSession(
            detector=wake_word,
            connect=connect,
            speaker=speaker,
            clock=time.monotonic,
            log=log,
            config=SessionConfig(
                segment=settings.segment,
                idle_seconds=settings.idle_seconds,
                threshold=settings.threshold,
                patience=settings.patience,
                min_peak=settings.min_peak,
                cooldown_seconds=settings.cooldown_seconds,
                no_speech_seconds=settings.no_speech_seconds,
                speech_threshold=settings.speech_threshold,
                preroll_seconds=settings.clip_seconds,
            ),
            ringing=lambda: notifier.ringing,
            interrupt=notifier.stop,
            save_clip=clips.save,
            speech=load_gauge(log),
            is_owner=lambda: not owner.enabled or owner.allows(wake_word.features()),
            owner_filtering=lambda: owner.enabled,
        )
        log.info(
            "voice.ready",
            threshold=settings.threshold,
            patience=settings.patience,
            min_peak=settings.min_peak,
            vad_threshold=settings.vad_threshold,
            cooldown_seconds=settings.cooldown_seconds,
            no_speech_seconds=settings.no_speech_seconds,
            speech_threshold=settings.speech_threshold,
            clip_seconds=settings.clip_seconds,
            owner_only=owner.enabled,
            owner_ready=owner.ready,
        )
        notify = asyncio.create_task(notifier.run())
        try:
            await session.run(microphone_frames(settings.input_device))
        finally:
            notify.cancel()


def main() -> None:
    # systemd stop: unwind and release audio
    signal.signal(signal.SIGTERM, lambda _signum, _frame: sys.exit(0))
    try:
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run())
    except ConfigError as exc:
        sys.exit(f"config error: {exc}")
    except TimeoutError:
        sys.exit("microphone stopped delivering audio")


if __name__ == "__main__":
    main()
