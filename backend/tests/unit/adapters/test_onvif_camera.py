from __future__ import annotations

from typing import TYPE_CHECKING, Self

import aiohttp
import pytest

from app.adapters.onvif import onvif_camera
from app.adapters.onvif.onvif_camera import CameraSettings, OnvifCamera
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from tests.fakes.clock import wall
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from types import TracebackType

JPEG = b"\xff\xd8\xff\xe0data"
SOAP = "<e><tt:Uri>http://cam:80/webcapture.jpg?command=snap&amp;channel=0</tt:Uri></e>"


class _Resp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    async def read(self) -> bytes:
        return self._body

    async def text(self) -> str:
        return self._body.decode()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, et: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None
    ) -> None:
        return None


class _Http:
    """Scripted stand-in for aiohttp.ClientSession; `gets` are consumed in order."""

    def __init__(
        self, gets: list[_Resp | BaseException], replies: list[_Resp | BaseException] | None = None
    ) -> None:
        self.gets = gets
        self.replies = replies or []
        self.get_urls: list[str] = []
        self.sent: list[tuple[str, str]] = []
        self.posts = 0

    def __call__(self, **_: object) -> Self:
        return self

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def post(self, url: str, *, data: str = "", **_: object) -> _Resp:
        self.posts += 1
        self.sent.append((url, data))
        if not self.replies:
            return _Resp(200, SOAP.encode())
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def get(self, url: str) -> _Resp:
        self.get_urls.append(url)
        item = self.gets.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _adapter(
    monkeypatch: pytest.MonkeyPatch, *gets: _Resp | BaseException
) -> tuple[OnvifCamera, _Http]:
    http = _Http(list(gets))
    monkeypatch.setattr(onvif_camera.aiohttp, "ClientSession", http)
    cam = CameraSettings("garagem", "cam", 8000, "admin", "pw")
    return OnvifCamera([cam], wall, RecordingLogger()), http


async def test_snapshot_fetches_jpeg_via_resolved_uri(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http = _adapter(monkeypatch, _Resp(200, JPEG))
    f = await adapter.snapshot("garagem")
    assert f.jpeg.startswith(b"\xff\xd8") and f.camera == "garagem"
    assert http.get_urls == ["http://cam:80/webcapture.jpg?command=snap&channel=0"]


async def test_uri_cached_and_reresolved_after_401(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http = _adapter(monkeypatch, _Resp(200, JPEG), _Resp(401, b""), _Resp(200, JPEG))
    await adapter.snapshot("garagem")
    await adapter.snapshot("garagem")
    assert http.posts == 2 and len(http.get_urls) == 3


async def test_non_image_200_body_raises_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ = _adapter(monkeypatch, _Resp(200, b"<html>error</html>"))
    with pytest.raises(CameraUnavailableError):
        await adapter.snapshot("garagem")


async def test_timeout_raises_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ = _adapter(monkeypatch, TimeoutError())
    with pytest.raises(CameraUnavailableError) as ei:
        await adapter.snapshot("garagem")
    assert isinstance(ei.value.__cause__, TimeoutError)


async def test_client_error_raises_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ = _adapter(monkeypatch, aiohttp.ClientConnectionError())
    with pytest.raises(CameraUnavailableError):
        await adapter.snapshot("garagem")


async def test_unknown_name_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ = _adapter(monkeypatch)
    with pytest.raises(UnknownCameraError):
        await adapter.snapshot("nope")
    assert adapter.names() == ("garagem",)


RTSP_SOAP = (
    "<e><tt:Uri>rtsp://192.168.0.47:554/user=admin&amp;password=&amp;onvif=0.sdp?real_stream"
    "</tt:Uri></e>"
)


def _ptz(
    monkeypatch: pytest.MonkeyPatch, *replies: _Resp | BaseException, password: str = "pw"
) -> tuple[OnvifCamera, _Http, RecordingLogger]:
    http = _Http([], list(replies))
    monkeypatch.setattr(onvif_camera.aiohttp, "ClientSession", http)
    logger = RecordingLogger()
    cam = CameraSettings("Portão", "192.168.0.47", 8899, "admin", password)
    return OnvifCamera([cam], wall, logger), http, logger


async def test_move_sends_continuous_move_with_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http, _ = _ptz(monkeypatch, _Resp(200, b"<ok/>"))
    await adapter.move("Portão", 0.5, 0.0, 0.0)
    url, body = http.sent[0]
    assert url == "http://192.168.0.47:8899/onvif/ptz_service"
    assert "ContinuousMove" in body and 'x="0.5"' in body
    assert "<Timeout>PT1S</Timeout>" in body


async def test_move_zero_sends_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http, _ = _ptz(monkeypatch, _Resp(200, b"<ok/>"))
    await adapter.move("Portão", 0.0, 0.0, 0.0)
    body = http.sent[0][1]
    assert "<Stop" in body and "ContinuousMove" not in body


async def test_move_network_error_wraps(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _, _ = _ptz(monkeypatch, aiohttp.ClientConnectionError())
    with pytest.raises(CameraUnavailableError) as ei:
        await adapter.move("Portão", 0.5, 0.0, 0.0)
    assert isinstance(ei.value.__cause__, aiohttp.ClientConnectionError)


async def test_move_refused_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _, _ = _ptz(monkeypatch, _Resp(500, b"<fault/>"))
    with pytest.raises(CameraUnavailableError):
        await adapter.move("Portão", 0.5, 0.0, 0.0)


async def test_move_unknown_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http, _ = _ptz(monkeypatch)
    with pytest.raises(UnknownCameraError):
        await adapter.move("nope", 0.5, 0.0, 0.0)
    assert http.sent == []


async def test_stream_uri_hd_injects_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http, _ = _ptz(monkeypatch, _Resp(200, RTSP_SOAP.encode()), password="p@ss:w")
    uri = await adapter.stream_uri("Portão", "hd")
    assert uri.startswith("rtsp://admin:p%40ss%3Aw@192.168.0.47:554/")
    assert "&amp;" not in uri and uri.endswith("onvif=0.sdp?real_stream")
    assert http.sent[0][0].endswith("/onvif/media_service")
    await adapter.stream_uri("Portão", "hd")
    assert len(http.sent) == 1


async def test_stream_uri_sd_uses_substream_path(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, http, _ = _ptz(monkeypatch)
    uri = await adapter.stream_uri("Portão", "sd")
    assert uri == (
        "rtsp://admin:pw@192.168.0.47:554/user=admin&password=pw&channel=1&stream=1.sdp?real_stream"
    )
    assert http.sent == []


async def test_stream_uri_never_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _, logger = _ptz(monkeypatch, _Resp(200, RTSP_SOAP.encode()))
    await adapter.stream_uri("Portão", "hd")
    await adapter.move("Portão", 0.0, 0.0, 0.0)
    assert "rtsp://" not in repr(logger.events) and "pw" not in repr(logger.events)


async def test_stream_uri_without_uri_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _, _ = _ptz(monkeypatch, _Resp(200, b"<fault/>"))
    with pytest.raises(CameraUnavailableError):
        await adapter.stream_uri("Portão", "hd")
