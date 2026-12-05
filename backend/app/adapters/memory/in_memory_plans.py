from __future__ import annotations

from app.domain.exceptions import PlanError
from app.ports.plans import PlansPort


class InMemoryPlans(PlansPort):
    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = dict(texts)
        self.backups: list[tuple[str, str]] = []

    async def read(self, front: str) -> str:
        if front not in self.texts:
            raise PlanError(f"plano de {front} ilegível")
        return self.texts[front]

    async def write(self, front: str, text: str) -> None:
        self.backups.append((front, await self.read(front)))
        self.texts[front] = text
