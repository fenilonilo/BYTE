from __future__ import annotations

from abc import ABC, abstractmethod


class LiveVideoPort(ABC):
    """WebRTC relay of camera streams (go2rtc in production)."""

    @abstractmethod
    async def answer(self, key: str, source: str, offer: str) -> str:
        """SDP answer for a viewer's offer on stream `key` pulled from `source`.

        Raises LiveVideoUnavailableError."""

    @abstractmethod
    async def ping(self) -> None:
        """Raises LiveVideoUnavailableError when the relay is unreachable."""
