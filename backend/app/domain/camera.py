from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

type Quality = Literal["hd", "sd"]
type ViewQuality = Literal["auto", "hd", "sd"]

DIRECTIONS: Mapping[str, tuple[float, float, float]] = {
    "esquerda": (-1.0, 0.0, 0.0),
    "direita": (1.0, 0.0, 0.0),
    "cima": (0.0, 1.0, 0.0),
    "baixo": (0.0, -1.0, 0.0),
    "zoom_in": (0.0, 0.0, 1.0),
    "zoom_out": (0.0, 0.0, -1.0),
}


@dataclass(frozen=True, slots=True)
class CameraFrame:
    camera: str
    jpeg: bytes
    taken_at: datetime


@dataclass(frozen=True, slots=True)
class LiveView:
    camera: str
    quality: ViewQuality
    opened_at: datetime


def ptz_vector(direction: str, speed: float = 0.5) -> tuple[float, float, float]:
    if direction not in DIRECTIONS:
        raise ValueError(f"unknown direction: {direction}")
    pan, tilt, zoom = DIRECTIONS[direction]
    return (pan * speed, tilt * speed, zoom * speed)
