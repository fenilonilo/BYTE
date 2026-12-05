from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Status = Literal["ok", "off", "degraded", "error"]
SUMMARY_LIMIT = 400


@dataclass(frozen=True, slots=True)
class ConfigIssue:
    """A setting that was invalid and fell back to its default. Never holds the value."""

    field: str
    env_name: str
    message: str


@dataclass(frozen=True, slots=True)
class RuntimeIssue:
    """A feature that could not be built at boot and is simply absent."""

    feature: str
    reason: str


@dataclass(frozen=True, slots=True)
class Check:
    key: str
    label: str
    area: str
    status: Status
    reason: str
    hint: str = ""


def _names(checks: list[Check], *, with_reason: bool) -> str:
    return "; ".join(f"{c.label} — {c.reason}" if with_reason else c.label for c in checks)


def summarize(checks: tuple[Check, ...]) -> str:
    """Spoken pt-BR summary: problems with their reason, then what is switched off."""
    bad = [c for c in checks if c.status in ("error", "degraded")]
    off = [c for c in checks if c.status == "off"]
    tail = f" Desligados: {_names(off, with_reason=False)}." if off else ""
    if not bad:
        return "Tudo funcionando." + tail
    text = f"Com problema: {_names(bad, with_reason=True)}.{tail}"
    return text if len(text) <= SUMMARY_LIMIT else text[: SUMMARY_LIMIT - 1] + "…"


def problem_count(checks: tuple[Check, ...]) -> int:
    return sum(c.status in ("error", "degraded") for c in checks)
