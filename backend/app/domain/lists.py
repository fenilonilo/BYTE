from __future__ import annotations

import re
from dataclasses import dataclass

_SEPARATOR = re.compile(r"\s*,\s*|\s+e\s+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ListItem:
    id: str
    title: str
    done: bool = False


def split_items(text: str) -> tuple[str, ...]:
    """'leite, café e pão' -> ('leite', 'café', 'pão'). Empty pieces are dropped."""
    return tuple(p.strip() for p in _SEPARATOR.split(text) if p.strip())
