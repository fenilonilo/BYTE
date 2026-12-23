"""Always-open link to WS /ws/notifications: Byte speaks first.

A reminder is played once; an alarm rings until the wake word stops it. No model is involved:
the server sends ready-made speech, the device plays it and acks.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, cast

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.ports.logger import LoggerPort
    from voice.owner import OwnerGate
    from voice.session import Socket, Speaker

RATE = 24_000
ALARM = "alarme"
RETRY_SECONDS = 5.0
# The detector scores a window of about 2 s and this mic has no AEC: in a 1.5 s pause every window
# still held the ring, and the wake word was missed. 4 s fits reaction, phrase and a clean window.
RING_PAUSE_SECONDS = 4.0
SPEAK_EVERY = 4  # rings per spoken message: a beep alone leaves more time to hear the owner
POLL_SECONDS = 0.1
MAX_VOLUME = 100


def _tone(freq: float, seconds: float, volume: float = 0.3) -> bytes:
    t = np.arange(int(RATE * seconds)) / RATE
    return (np.sin(2 * np.pi * freq * t) * volume * 32767).astype(np.int16).tobytes()


def _silence(seconds: float) -> bytes:
    return bytes(int(RATE * seconds) * 2)


CHIME = _tone(660, 0.15) + _tone(880, 0.2) + _silence(0.2)
BEEPS = (_tone(880, 0.2) + _silence(0.1)) * 3 + _silence(0.3)
# "Ei Byte" heard: short and rising, so the owner knows to speak
WAKE_CHIME = _tone(880, 0.08) + _tone(1320, 0.1)


class Notifier:
    def __init__(
        self,
        *,
        connect: Callable[[], Awaitable[Socket]],
        speaker: Speaker,
        log: LoggerPort,
        idle: Callable[[], bool],
        clock: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        ring_seconds: float = 300.0,
        mixer: Callable[[int | None], Awaitable[int | None]] | None = None,
        owner: OwnerGate | None = None,
        listen: Callable[[], None] = lambda: None,
    ) -> None:
        self._connect = connect
        self._mixer = mixer
        self._owner = owner
        self._listen = listen
        self._speaker = speaker
        self._log = log
        self._idle = idle
        self._clock = clock
        self._sleep = sleep
        self._ring_seconds = ring_seconds
        self._playing = False
        self._stopped = False
        self._done: object = None  # last id played: not played again if its ack was lost

    @property
    def ringing(self) -> bool:
        """A reminder or alarm is playing and nobody has silenced it yet."""
        return self._playing and not self._stopped

    def stop(self) -> bool:
        """The wake word was heard: silence a playing reminder or alarm. True if one was."""
        if not self.ringing:
            return False
        self._stopped = True
        self._speaker.clear()
        return True

    async def run(self) -> None:
        while True:
            try:
                await self._serve(await self._connect())
            except Exception as exc:  # any failure: wait and reconnect, never give up
                self._log.warning("voice.notify_link_failed", error=type(exc).__name__)
            # ponytail: a fixed retry; two daemons on one token would take turns every 5 s
            await self._sleep(RETRY_SECONDS)

    async def _serve(self, ws: Socket) -> None:
        self._log.info("voice.notify_linked")
        await self._volume(ws, None)  # the server shows what the card holds from the start
        await self._report_owner(ws)
        header: dict[str, object] | None = None
        # shortcut: a volume change waits while a reminder or alarm plays in this loop
        async for message in ws:
            if isinstance(message, str):
                event = cast("dict[str, object]", json.loads(message))
                if event.get("type") == "volume":
                    await self._volume(ws, event.get("level"))
                    continue  # between a reminder's header and its audio: keep the header
                if event.get("type") == "owner_only":
                    await self._set_owner(ws, event.get("on"))
                    continue
                header = event if event.get("type") == "reminder" else None
            elif header is not None:
                rid = header.get("id")
                heard = False
                if rid != self._done:
                    await self._play(header.get("kind") == ALARM, message)
                    self._done = rid
                    heard = not self._stopped
                await ws.send(json.dumps({"type": "ack", "id": rid}))
                if heard and header.get("ask") is True:  # after the ack: it starts the 15 minutes
                    self._listen()
                header = None

    async def _set_owner(self, ws: Socket, on: object) -> None:
        if self._owner is None or not isinstance(on, bool):
            return
        self._owner.set(on)
        await self._report_owner(ws)

    async def _report_owner(self, ws: Socket) -> None:
        if self._owner is None:
            return
        report = {"type": "owner_only", "on": self._owner.enabled, "ready": self._owner.ready}
        await ws.send(json.dumps(report))

    async def _volume(self, ws: Socket, level: object) -> None:
        """Set the speaker volume the server asked for (anything else only reads it); report it."""
        if self._mixer is None:
            return
        valid = isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= MAX_VOLUME
        held = await self._mixer(cast("int", level) if valid else None)
        if held is None:
            self._log.warning("voice.mixer_failed")
            return
        await ws.send(json.dumps({"type": "volume", "level": held}))

    async def _play(self, alarm: bool, speech: bytes) -> None:
        while not self._idle():  # never talk over a live conversation
            await self._sleep(POLL_SECONDS)
        self._playing, self._stopped = True, False
        try:
            if not alarm:
                self._speaker.play(CHIME + speech)
                await self._drain()
                return
            # safety cap: an alarm nobody stops must not ring all day
            deadline = self._clock() + self._ring_seconds
            rings = 0
            while not self._stopped and self._clock() < deadline:
                self._speaker.play(BEEPS + speech if rings % SPEAK_EVERY == 0 else BEEPS)
                rings += 1
                await self._drain()
                await self._pause(self._clock() + RING_PAUSE_SECONDS)
            self._log.info("voice.alarm_done", stopped=self._stopped)
        finally:
            self._playing = False

    async def _drain(self) -> None:
        while self._speaker.busy() and not self._stopped:
            await self._sleep(POLL_SECONDS)

    async def _pause(self, until: float) -> None:
        while self._clock() < until and not self._stopped:
            await self._sleep(POLL_SECONDS)
