from __future__ import annotations

import asyncio
import json
import os
import time
from typing import TYPE_CHECKING, cast

from app.domain.exceptions import StateError
from app.ports.state import StatePort, checked_key

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class JsonState(StatePort):
    """One private `<key>.json` per key, replaced atomically."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    async def read(self, key: str) -> dict[str, object]:
        path = self._dir / f"{checked_key(key)}.json"
        try:
            return await asyncio.to_thread(self._read, path)
        except OSError as exc:
            raise StateError(f"cannot read state: {key}") from exc

    async def write(self, key: str, value: Mapping[str, object]) -> None:
        path = self._dir / f"{checked_key(key)}.json"
        text = json.dumps(dict(value), ensure_ascii=False)
        try:
            await asyncio.to_thread(self._write, path, text)
        except OSError as exc:
            raise StateError(f"cannot write state: {key}") from exc

    def _read(self, path: Path) -> dict[str, object]:
        try:
            raw: object = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except ValueError:
            raw = None
        if isinstance(raw, dict):
            return cast("dict[str, object]", raw)
        # a bad file must not silence anything; set it aside so the owner can recover it
        path.replace(path.with_name(f"{path.name}.corrupt-{int(time.time())}"))
        return {}

    def _write(self, path: Path, text: str) -> None:
        # the folder holds notice texts: the owner of the process only
        self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._dir.chmod(0o700)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(tmp, path)
