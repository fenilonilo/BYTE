from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


class ServerSpeaker:
    """Volume of the server's own speaker, owned by the voice client on the host.

    The voice client sets the sound card and reports what it really holds; this only relays."""

    def __init__(self) -> None:
        self._send: Callable[[int], Awaitable[None]] | None = None
        self.volume: int | None = None

    @property
    def linked(self) -> bool:
        return self._send is not None

    def attach(self, send: Callable[[int], Awaitable[None]]) -> None:
        self._send = send
        self.volume = None  # unknown until the client reports it

    def detach(self, send: Callable[[int], Awaitable[None]]) -> None:
        if self._send is send:
            self._send = None
            self.volume = None

    def reported(self, volume: int) -> None:
        self.volume = max(0, min(100, volume))

    async def set(self, volume: int) -> bool:
        """Ask the voice client for this volume; False when no voice client is linked."""
        if self._send is None:
            return False
        await self._send(volume)
        self.volume = volume  # the client's report corrects it if the card rounds
        return True
