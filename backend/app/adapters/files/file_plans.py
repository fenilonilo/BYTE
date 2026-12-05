from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING

from app.domain.exceptions import PlanError
from app.ports.plans import PlansPort

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

FILES = {
    "go": "golang/PLANO-DIA-A-DIA.md",
    "corrida": "projetos-claude/corrida/conhecimento/plano-corrida.md",
}


class FilePlans(PlansPort):
    """The Organizacao folder on disk. Each write leaves `<name>.<timestamp>.bak` beside it."""

    def __init__(self, root: Path, clock: Callable[[], datetime] = datetime.now) -> None:
        self._root = root
        self._clock = clock

    def _path(self, front: str) -> Path:
        if front not in FILES:
            raise PlanError(f"frente desconhecida: {front}")
        return self._root / FILES[front]

    async def read(self, front: str) -> str:
        path = self._path(front)
        try:
            return await asyncio.to_thread(path.read_text, encoding="utf-8")
        except OSError as exc:
            raise PlanError(f"plano de {front} ilegível") from exc

    async def write(self, front: str, text: str) -> None:
        path = self._path(front)
        try:
            await asyncio.to_thread(self._write, path, text)
        except OSError as exc:
            raise PlanError(f"plano de {front} não gravado") from exc

    def _write(self, path: Path, text: str) -> None:
        stamp = self._clock().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.{stamp}.bak")
        backup.write_bytes(path.read_bytes())
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
