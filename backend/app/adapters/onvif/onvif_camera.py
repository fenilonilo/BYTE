from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote
from xml.sax.saxutils import escape

import aiohttp

from app.adapters.onvif.ws_security import security_header
from app.domain.camera import CameraFrame
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from app.ports.camera import CameraPort

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from app.domain.camera import Quality
    from app.ports.logger import LoggerPort

JPEG_SOI = b"\xff\xd8"
OK = 200
STALE_URI = (401, 404)
_URI = re.compile(r"<(?:\w+:)?Uri>\s*([^<]+?)\s*</(?:\w+:)?Uri>")
_ENVELOPE = (
    '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Header>{header}</s:Header>'
    "<s:Body>{body}</s:Body></s:Envelope>"
)
_MEDIA = 'xmlns="http://www.onvif.org/ver10/media/wsdl"'
_PTZ = 'xmlns="http://www.onvif.org/ver20/ptz/wsdl"'
_SCHEMA = 'xmlns="http://www.onvif.org/ver10/schema"'
_SNAPSHOT = f"<GetSnapshotUri {_MEDIA}><ProfileToken>000</ProfileToken></GetSnapshotUri>"
_STREAM = (
    f"<GetStreamUri {_MEDIA}><StreamSetup><Stream {_SCHEMA}>RTP-Unicast</Stream>"
    f"<Transport {_SCHEMA}><Protocol>RTSP</Protocol></Transport></StreamSetup>"
    "<ProfileToken>000</ProfileToken></GetStreamUri>"
)
# Timeout: the camera stops by itself if the viewer's "stop" never arrives
_MOVE = (
    f"<ContinuousMove {_PTZ}><ProfileToken>000</ProfileToken><Velocity>"
    f'<PanTilt {_SCHEMA} x="{{pan}}" y="{{tilt}}"/><Zoom {_SCHEMA} x="{{zoom}}"/>'
    "</Velocity><Timeout>PT1S</Timeout></ContinuousMove>"
)
_STOP = (
    f"<Stop {_PTZ}><ProfileToken>000</ProfileToken><PanTilt>true</PanTilt><Zoom>true</Zoom></Stop>"
)
RTSP_PORT = 554
# shortcut: XiongMai substream path guessed from the vendor's URL scheme; ONVIF gives one URI
SD_PATH = "user={user}&password={password}&channel=1&stream=1.sdp?real_stream"
_RTSP_PATH = re.compile(r"^rtsp://[^/]+/(.*)$")


@dataclass(frozen=True, slots=True)
class CameraSettings:
    name: str
    host: str
    onvif_port: int
    user: str
    password: str


class OnvifCamera(CameraPort):
    def __init__(
        self,
        cameras: Sequence[CameraSettings],
        clock: Callable[[], datetime],
        logger: LoggerPort,
        timeout: float = 5.0,
    ) -> None:
        self._cameras = {c.name: c for c in cameras}
        self._clock = clock
        self._logger = logger
        self._timeout = timeout
        self._uris: dict[str, str] = {}
        self._rtsp: dict[str, str] = {}

    def names(self) -> tuple[str, ...]:
        return tuple(self._cameras)

    def _camera(self, name: str) -> CameraSettings:
        cam = self._cameras.get(name)
        if cam is None:
            raise UnknownCameraError(name)
        return cam

    async def move(self, name: str, pan: float, tilt: float, zoom: float) -> None:
        cam = self._camera(name)
        body = _MOVE.format(pan=pan, tilt=tilt, zoom=zoom) if pan or tilt or zoom else _STOP
        started = time.monotonic()
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            ) as session:
                status, _ = await self._soap(session, cam, "ptz_service", body)
        except (TimeoutError, aiohttp.ClientError) as exc:
            self._log("camera.ptz", name, "error", started)
            raise CameraUnavailableError(f"camera {name} unreachable") from exc
        if status != OK:
            self._log("camera.ptz", name, "refused", started)
            raise CameraUnavailableError(f"camera {name} refused the move")
        self._log("camera.ptz", name, "ok", started)

    async def stream_uri(self, name: str, quality: Quality) -> str:
        cam = self._camera(name)
        host = f"rtsp://{quote(cam.user, safe='')}:{quote(cam.password, safe='')}@{cam.host}"
        if quality == "sd":
            return f"{host}:{RTSP_PORT}/" + SD_PATH.format(user=cam.user, password=cam.password)
        if name not in self._rtsp:
            self._rtsp[name] = await self._stream_path(cam)
        return f"{host}:{RTSP_PORT}/{self._rtsp[name]}"

    async def _stream_path(self, cam: CameraSettings) -> str:
        started = time.monotonic()
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            ) as session:
                status, text = await self._soap(session, cam, "media_service", _STREAM)
        except (TimeoutError, aiohttp.ClientError) as exc:
            self._log("camera.stream_uri", cam.name, "error", started)
            raise CameraUnavailableError(f"camera {cam.name} unreachable") from exc
        found = _URI.search(text)
        path = _RTSP_PATH.match(found.group(1).replace("&amp;", "&")) if found else None
        if status != OK or path is None:
            self._log("camera.stream_uri", cam.name, "bad_response", started)
            raise CameraUnavailableError(f"camera {cam.name} gave no stream uri")
        self._log("camera.stream_uri", cam.name, "ok", started)
        return path.group(1)

    def _log(self, event: str, name: str, status: str, started: float) -> None:
        ms = int((time.monotonic() - started) * 1000)
        if status == "ok":
            self._logger.info(event, camera=name, status=status, ms=ms)
        else:
            self._logger.warning(event, camera=name, status=status, ms=ms)

    async def snapshot(self, name: str) -> CameraFrame:
        cam = self._camera(name)
        started = time.monotonic()
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            ) as session:
                body = await self._fetch(session, cam)
        except (TimeoutError, aiohttp.ClientError) as exc:
            self._log("camera.snapshot", name, "error", started)
            raise CameraUnavailableError(f"camera {name} unreachable") from exc
        except CameraUnavailableError:
            self._log("camera.snapshot", name, "bad_response", started)
            raise
        self._log("camera.snapshot", name, "ok", started)
        return CameraFrame(camera=name, jpeg=body, taken_at=self._clock())

    async def _fetch(self, session: aiohttp.ClientSession, cam: CameraSettings) -> bytes:
        for attempt in range(2):
            uri = self._uris.get(cam.name) or await self._resolve(session, cam)
            self._uris[cam.name] = uri
            async with session.get(uri) as resp:
                if resp.status in STALE_URI and attempt == 0:
                    del self._uris[cam.name]
                    continue
                body = await resp.read()
                if resp.status != OK or not body.startswith(JPEG_SOI):
                    raise CameraUnavailableError(f"camera {cam.name} returned no image")
                return body
        raise CameraUnavailableError(f"camera {cam.name} returned no image")

    async def _resolve(self, session: aiohttp.ClientSession, cam: CameraSettings) -> str:
        status, text = await self._soap(session, cam, "media_service", _SNAPSHOT)
        found = _URI.search(text)
        if status != OK or found is None:
            raise CameraUnavailableError(f"camera {cam.name} gave no snapshot uri")
        return found.group(1).replace("&amp;", "&")

    async def _soap(
        self, session: aiohttp.ClientSession, cam: CameraSettings, service: str, body: str
    ) -> tuple[int, str]:
        envelope = _ENVELOPE.format(
            header=security_header(escape(cam.user), cam.password), body=body
        )
        url = f"http://{cam.host}:{cam.onvif_port}/onvif/{service}"
        async with session.post(
            url, data=envelope, headers={"Content-Type": "application/soap+xml"}
        ) as resp:
            return resp.status, await resp.text()
