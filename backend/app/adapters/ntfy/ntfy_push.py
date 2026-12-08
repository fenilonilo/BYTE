from __future__ import annotations

import aiohttp

from app.ports.push import PushPort

HTTP_TIMEOUT = 5.0
TAGS = {"urgent": "alarm_clock", "default": "bell"}
OK = 200


class NtfyPush(PushPort):
    """Self-hosted ntfy (the phone reaches it over Tailscale). Failures never reach callers."""

    def __init__(self, url: str, token: str | None = None) -> None:
        self._url = url
        self._token = token
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT))
        return self._session

    async def send(self, title: str, body: str, priority: str, link: str | None = None) -> bool:
        headers = {"Title": title, "Priority": priority, "Tags": TAGS.get(priority, "bell")}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            async with self._http().post(
                self._url, data=body.encode(), headers=headers
            ) as response:
                return response.status == OK
        except (aiohttp.ClientError, TimeoutError):
            return False

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()
