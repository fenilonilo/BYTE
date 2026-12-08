from __future__ import annotations

from app.domain.exceptions import LiveVideoUnavailableError
from app.ports.live_video import LiveVideoPort


class FakeLiveVideo(LiveVideoPort):
    def __init__(self, *, down: bool = False) -> None:
        self.down = down
        self.offers: list[tuple[str, str, str]] = []

    async def answer(self, key: str, source: str, offer: str) -> str:
        if self.down:
            raise LiveVideoUnavailableError(key)
        self.offers.append((key, source, offer))
        return "v=0 answer"

    async def ping(self) -> None:
        if self.down:
            raise LiveVideoUnavailableError("down")
