from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from app.domain.camera import CameraFrame, LiveView, ptz_vector
from app.domain.exceptions import (
    CameraUnavailableError,
    DomainError,
    LiveVideoUnavailableError,
    UnknownCameraError,
)


def test_frame_is_frozen_and_carries_fields() -> None:
    f = CameraFrame(
        camera="garagem", jpeg=b"\xff\xd8\xff", taken_at=datetime(2026, 12, 7, tzinfo=UTC)
    )
    assert f.camera == "garagem" and f.jpeg.startswith(b"\xff\xd8")
    with pytest.raises(FrozenInstanceError):
        f.camera = "x"  # type: ignore[misc]


def test_errors_are_domain_errors() -> None:
    assert issubclass(UnknownCameraError, DomainError)
    assert issubclass(CameraUnavailableError, DomainError)


@pytest.mark.parametrize(
    ("word", "vec"),
    [
        ("esquerda", (-0.5, 0.0, 0.0)),
        ("direita", (0.5, 0.0, 0.0)),
        ("cima", (0.0, 0.5, 0.0)),
        ("baixo", (0.0, -0.5, 0.0)),
        ("zoom_in", (0.0, 0.0, 0.5)),
        ("zoom_out", (0.0, 0.0, -0.5)),
    ],
)
def test_ptz_vector(word: str, vec: tuple[float, float, float]) -> None:
    assert ptz_vector(word) == vec


def test_ptz_vector_scales_by_speed() -> None:
    assert ptz_vector("direita", 1.0) == (1.0, 0.0, 0.0)


def test_ptz_vector_unknown() -> None:
    with pytest.raises(ValueError, match="girar"):
        ptz_vector("girar")


def test_live_view_is_frozen() -> None:
    v = LiveView(camera="Portão", quality="auto", opened_at=datetime(2026, 12, 7, tzinfo=UTC))
    with pytest.raises(FrozenInstanceError):
        v.camera = "x"  # type: ignore[misc]


def test_live_video_error_is_domain_error() -> None:
    assert issubclass(LiveVideoUnavailableError, DomainError)
