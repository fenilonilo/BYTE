from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from app.domain.exceptions import StateError

if TYPE_CHECKING:
    from collections.abc import Mapping

_KEY = re.compile(r"[a-z_]{1,32}")


class StatePort(ABC):
    """Small named values that must survive a restart."""

    @abstractmethod
    async def read(self, key: str) -> dict[str, object]:
        """The stored value, empty when there is none."""

    @abstractmethod
    async def write(self, key: str, value: Mapping[str, object]) -> None:
        """Replace the whole value of `key`."""


def checked_key(key: str) -> str:
    if not _KEY.fullmatch(key):
        raise StateError(f"bad state key: {key!r}")
    return key
