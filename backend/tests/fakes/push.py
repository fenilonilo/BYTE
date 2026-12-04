from __future__ import annotations

from app.ports.push import PushPort


class RecordingPush(PushPort):
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, title: str, body: str, priority: str) -> bool:
        self.sent.append((title, body, priority))
        return self.ok
