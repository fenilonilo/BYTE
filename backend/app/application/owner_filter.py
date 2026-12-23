from __future__ import annotations

import asyncio
import contextlib
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

REPORT_SECONDS = 2.0


class OwnerOutcome(StrEnum):
    DONE = "done"
    OFFLINE = "offline"
    NOT_TRAINED = "not_trained"
    UNKNOWN = "unknown"


class OwnerFilter:
    """ "Only my voice wakes you", held by the voice client on the host.

    The voice client stores the choice and reports what it really holds; this only relays."""

    def __init__(self, timeout: float = REPORT_SECONDS) -> None:
        self._timeout = timeout
        self._send: Callable[[bool], Awaitable[None]] | None = None
        self._reported = asyncio.Event()
        self._lock = asyncio.Lock()
        self.on = False
        self.ready = False

    @property
    def linked(self) -> bool:
        return self._send is not None

    def attach(self, send: Callable[[bool], Awaitable[None]]) -> None:
        self._send = send
        self.on = self.ready = False  # unknown until the client reports it

    def detach(self, send: Callable[[bool], Awaitable[None]]) -> None:
        if self._send is send:
            self._send = None
            self.on = self.ready = False

    def reported(self, on: bool, ready: bool) -> None:
        self.on, self.ready = on, ready
        self._reported.set()

    async def set(self, on: bool) -> OwnerOutcome:
        """Ask the voice client for this choice and wait for it to say what it holds."""
        async with self._lock:
            if self._send is None:
                return OwnerOutcome.OFFLINE
            self._reported.clear()
            await self._send(on)
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._timeout):
                    while True:
                        await self._reported.wait()
                        self._reported.clear()
                        if on and not self.ready:
                            return OwnerOutcome.NOT_TRAINED
                        # the report sent on link may cross the request: keep waiting for ours
                        if self.on == on:
                            return OwnerOutcome.DONE
            return OwnerOutcome.UNKNOWN


def outcome_text(outcome: OwnerOutcome, on: bool) -> str:
    """What the owner hears or reads."""
    if outcome is OwnerOutcome.OFFLINE:
        return "O aparelho de voz está desligado."
    if outcome is OwnerOutcome.NOT_TRAINED:
        return "Ainda não treinei com a sua voz."
    if outcome is OwnerOutcome.UNKNOWN:
        return "Estado desconhecido: o aparelho de voz não confirmou."
    if on:
        return "Pronto, agora só você me chama por voz."
    return "Pronto, qualquer pessoa pode me chamar por voz."
