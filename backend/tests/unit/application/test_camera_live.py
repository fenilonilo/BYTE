from __future__ import annotations

import pytest

from app.application.camera_live import CameraLive, LiveListener
from app.domain.exceptions import LiveVideoUnavailableError, UnknownCameraError
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import WALL, wall
from tests.fakes.live_video import FakeLiveVideo

NAMES = {"Área do Fundo": b"\xff\xd8", "Portão": b"\xff\xd8"}


class _Count(LiveListener):
    def __init__(self) -> None:
        self.calls = 0

    async def live_changed(self) -> None:
        self.calls += 1


class _Raising(LiveListener):
    async def live_changed(self) -> None:
        raise RuntimeError("panel link broke")


def _live(video: FakeLiveVideo | None = None) -> tuple[CameraLive, _Count]:
    live = CameraLive(FakeCameraPort(NAMES, clock=wall), video or FakeLiveVideo(), wall)
    seen = _Count()
    live.attach(seen)
    return live, seen


async def test_open_sets_view_and_notifies() -> None:
    live, seen = _live()
    view = await live.open("Portão")
    assert live.current() == view
    assert (view.camera, view.quality, view.opened_at) == ("Portão", "auto", WALL)
    assert seen.calls == 1


async def test_open_second_replaces_first() -> None:
    live, seen = _live()
    await live.open("Portão", "hd")
    await live.open("Área do Fundo", "sd")
    current = live.current()
    assert current is not None and (current.camera, current.quality) == ("Área do Fundo", "sd")
    assert seen.calls == 2


async def test_close_clears_and_notifies() -> None:
    live, seen = _live()
    await live.open("Portão")
    await live.close()
    assert live.current() is None and seen.calls == 2


async def test_close_when_empty_is_silent() -> None:
    live, seen = _live()
    await live.close()
    assert seen.calls == 0


async def test_open_unknown_raises() -> None:
    live, seen = _live()
    with pytest.raises(UnknownCameraError):
        await live.open("Garagem")
    assert live.current() is None and seen.calls == 0


async def test_answer_uses_opaque_key_and_stream_uri() -> None:
    video = FakeLiveVideo()
    live, _ = _live(video)
    assert await live.answer("Portão", "sd", "v=0 offer") == "v=0 answer"
    assert video.offers == [("cam1_sd", "rtsp://fake/Portão/sd", "v=0 offer")]


async def test_answer_unknown_raises() -> None:
    live, _ = _live()
    with pytest.raises(UnknownCameraError):
        await live.answer("Garagem", "hd", "v=0 offer")


async def test_answer_video_down_raises() -> None:
    live, _ = _live(FakeLiveVideo(down=True))
    with pytest.raises(LiveVideoUnavailableError):
        await live.answer("Portão", "hd", "v=0 offer")


async def test_listener_error_is_swallowed_and_detach_stops_calls() -> None:
    live, seen = _live()
    live.attach(_Raising())
    await live.open("Portão")
    live.detach(seen)
    await live.close()
    assert seen.calls == 1
