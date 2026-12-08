from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, cast

import aiohttp

from app.domain.exceptions import LiveVideoUnavailableError
from app.ports.live_video import LiveVideoPort

if TYPE_CHECKING:
    from app.ports.logger import LoggerPort

OK_RANGE = range(200, 300)


class Go2rtcVideo(LiveVideoPort):
    """go2rtc's HTTP API: registers camera streams and relays WebRTC SDP. Never logs sources."""

    def __init__(self, base_url: str, logger: LoggerPort, timeout: float = 5.0) -> None:
        self._base = base_url.rstrip("/")
        self._logger = logger
        self._timeout = timeout

    async def answer(self, key: str, source: str, offer: str) -> str:
        started = time.monotonic()
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            ) as session:
                if key not in await self._streams(session):
                    # PATCH stays in memory; PUT also writes the source (credentials) to the config
                    await self._call(session, "PATCH", "/api/streams", {"name": key, "src": source})
                sdp = await self._call(session, "POST", "/api/webrtc", {"src": key}, offer)
        except (TimeoutError, aiohttp.ClientError, ValueError) as exc:
            self._log(key, "error", started)
            raise LiveVideoUnavailableError(f"live video {key} unavailable") from exc
        self._log(key, "ok", started)
        return sdp

    async def ping(self) -> None:
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            ) as session:
                await self._streams(session)
        except (TimeoutError, aiohttp.ClientError, ValueError) as exc:
            raise LiveVideoUnavailableError("live video relay unreachable") from exc

    async def _streams(self, session: aiohttp.ClientSession) -> dict[str, object]:
        found: object = json.loads(await self._call(session, "GET", "/api/streams", None))
        if not isinstance(found, dict):
            raise ValueError("streams is not an object")
        return cast("dict[str, object]", found)

    async def _call(
        self,
        session: aiohttp.ClientSession,
        method: str,
        path: str,
        params: dict[str, str] | None,
        sdp: str | None = None,
    ) -> str:
        headers = {"Content-Type": "application/sdp"} if sdp is not None else None
        async with session.request(
            method, self._base + path, params=params, data=sdp, headers=headers
        ) as resp:
            body = await resp.text()
            if resp.status not in OK_RANGE:
                raise ValueError(f"go2rtc {method} {path} -> {resp.status}")
            return body

    def _log(self, key: str, status: str, started: float) -> None:
        ms = int((time.monotonic() - started) * 1000)
        log = self._logger.info if status == "ok" else self._logger.warning
        log("live.answer", stream=key, status=status, ms=ms)
