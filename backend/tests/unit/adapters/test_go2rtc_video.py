from __future__ import annotations

from typing import TYPE_CHECKING, Self

import aiohttp
import pytest

from app.adapters.go2rtc import go2rtc_video
from app.adapters.go2rtc.go2rtc_video import Go2rtcVideo
from app.domain.exceptions import LiveVideoUnavailableError
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from types import TracebackType

SOURCE = "rtsp://admin:secret@192.168.0.47:554/x"


class _Resp:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    async def text(self) -> str:
        return self._body

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, et: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None
    ) -> None:
        return None


class _Http:
    """Scripted aiohttp.ClientSession: replies consumed in order, calls recorded."""

    def __init__(self, replies: list[_Resp | BaseException]) -> None:
        self.replies = replies
        self.calls: list[tuple[str, str, dict[str, str], str]] = []

    def __call__(self, **_: object) -> Self:
        return self

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        data: str | None = None,
        **_: object,
    ) -> _Resp:
        self.calls.append((method, url, params or {}, data or ""))
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _adapter(
    monkeypatch: pytest.MonkeyPatch, *replies: _Resp | BaseException
) -> tuple[Go2rtcVideo, _Http, RecordingLogger]:
    http = _Http(list(replies))
    monkeypatch.setattr(go2rtc_video.aiohttp, "ClientSession", http)
    logger = RecordingLogger()
    return Go2rtcVideo("http://go2rtc:1984", logger), http, logger


async def test_answer_patches_source_then_relays(monkeypatch: pytest.MonkeyPatch) -> None:
    video, http, _ = _adapter(monkeypatch, _Resp(200, ""), _Resp(201, "v=0 answer"))
    assert await video.answer("cam0_hd", SOURCE, "v=0 offer") == "v=0 answer"
    assert [(m, u) for m, u, _, _ in http.calls] == [
        ("PATCH", "http://go2rtc:1984/api/streams"),
        ("POST", "http://go2rtc:1984/api/webrtc"),
    ]
    assert http.calls[0][2] == {"name": "cam0_hd", "src": f"ffmpeg:{SOURCE}#video=h264"}
    assert http.calls[1][2] == {"src": "cam0_hd"} and http.calls[1][3] == "v=0 offer"


async def test_answer_reapplies_a_changed_source(monkeypatch: pytest.MonkeyPatch) -> None:
    video, http, _ = _adapter(
        monkeypatch, _Resp(200, ""), _Resp(201, "a"), _Resp(200, ""), _Resp(201, "b")
    )
    await video.answer("cam0_hd", SOURCE, "v=0 offer")
    await video.answer("cam0_hd", "rtsp://admin:new@192.168.0.9:554/x", "v=0 offer")
    patches = [p["src"] for m, _, p, _ in http.calls if m == "PATCH"]
    assert patches == [
        f"ffmpeg:{SOURCE}#video=h264",
        "ffmpeg:rtsp://admin:new@192.168.0.9:554/x#video=h264",
    ]


async def test_answer_timeout_raises_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    video, _, _ = _adapter(monkeypatch, TimeoutError())
    with pytest.raises(LiveVideoUnavailableError) as ei:
        await video.answer("cam0_hd", SOURCE, "v=0 offer")
    assert isinstance(ei.value.__cause__, TimeoutError)


async def test_answer_non_2xx_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    video, _, _ = _adapter(monkeypatch, _Resp(200, ""), _Resp(500, "boom"))
    with pytest.raises(LiveVideoUnavailableError):
        await video.answer("cam0_hd", SOURCE, "v=0 offer")


async def test_logs_and_error_never_contain_source(monkeypatch: pytest.MonkeyPatch) -> None:
    video, _, logger = _adapter(
        monkeypatch,
        _Resp(200, ""),
        _Resp(201, "v=0 answer"),
        aiohttp.ClientConnectionError(SOURCE),
    )
    await video.answer("cam0_hd", SOURCE, "v=0 offer")
    with pytest.raises(LiveVideoUnavailableError) as ei:
        await video.answer("cam0_hd", SOURCE, "v=0 offer")
    assert "secret" not in str(ei.value) and "secret" not in repr(logger.events)
    assert "offer" not in repr(logger.events)


async def test_ping_ok_and_down(monkeypatch: pytest.MonkeyPatch) -> None:
    video, _, _ = _adapter(monkeypatch, _Resp(200, "{}"), aiohttp.ClientConnectionError())
    await video.ping()
    with pytest.raises(LiveVideoUnavailableError):
        await video.ping()
