from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

import aiohttp

from app.adapters.onvif.ws_security import security_header
from app.domain.camera import CameraFrame
from app.domain.exceptions import CameraUnavailableError, UnknownCameraError
from app.ports.camera import CameraPort

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from app.ports.logger import LoggerPort

JPEG_SOI = b"\xff\xd8"
OK = 200
STALE_URI = (401, 404)
_URI = re.compile(r"<(?:\w+:)?Uri>\s*([^<]+?)\s*</(?:\w+:)?Uri>")
_ENVELOPE = (
    '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Header>{header}</s:Header>'
    '<s:Body><GetSnapshotUri xmlns="http://www.onvif.org/ver10/media/wsdl">'
    "<ProfileToken>000</ProfileToken></GetSnapshotUri></s:Body></s:Envelope>"
)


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

    def names(self) -> tuple[str, ...]:
        return tuple(self._cameras)

    async def snapshot(self, name: str) -> CameraFrame:
        cam = self._cameras.get(name)
        if cam is None:
            raise UnknownCameraError(name)
        started = time.monotonic()
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            ) as session:
                body = await self._fetch(session, cam)
        except (TimeoutError, aiohttp.ClientError) as exc:
            self._fail(name, "error", started)
            raise CameraUnavailableError(f"camera {name} unreachable") from exc
        except CameraUnavailableError:
            self._fail(name, "bad_response", started)
            raise
        self._logger.info(
            "camera.snapshot", camera=name, status="ok", ms=int((time.monotonic() - started) * 1000)
        )
        return CameraFrame(camera=name, jpeg=body, taken_at=self._clock())

    def _fail(self, name: str, status: str, started: float) -> None:
        self._logger.warning(
            "camera.snapshot",
            camera=name,
            status=status,
            ms=int((time.monotonic() - started) * 1000),
        )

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
        envelope = _ENVELOPE.format(header=security_header(escape(cam.user), cam.password))
        url = f"http://{cam.host}:{cam.onvif_port}/onvif/media_service"
        async with session.post(
            url, data=envelope, headers={"Content-Type": "application/soap+xml"}
        ) as resp:
            text = await resp.text()
            found = _URI.search(text)
            if resp.status != OK or found is None:
                raise CameraUnavailableError(f"camera {cam.name} gave no snapshot uri")
            return found.group(1).replace("&amp;", "&")
