from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from app.domain.camera import CameraFrame
from app.domain.exceptions import CameraUnavailableError, DomainError, UnknownCameraError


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
