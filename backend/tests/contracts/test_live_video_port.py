from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import LiveVideoUnavailableError
from tests.fakes.live_video import FakeLiveVideo

if TYPE_CHECKING:
    from app.ports.live_video import LiveVideoPort


async def test_answer_returns_sdp() -> None:
    video: LiveVideoPort = FakeLiveVideo()
    assert (await video.answer("cam0_hd", "rtsp://x", "v=0 offer")).startswith("v=0")


async def test_down_raises_on_answer_and_ping() -> None:
    video: LiveVideoPort = FakeLiveVideo(down=True)
    with pytest.raises(LiveVideoUnavailableError):
        await video.answer("cam0_hd", "rtsp://x", "v=0 offer")
    with pytest.raises(LiveVideoUnavailableError):
        await video.ping()
