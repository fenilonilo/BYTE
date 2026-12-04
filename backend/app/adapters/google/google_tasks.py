from __future__ import annotations

import time
import urllib.parse
from typing import Any

import aiohttp

from app.domain.exceptions import ListError
from app.domain.lists import ListItem
from app.ports.lists import TaskListsPort

API = "https://tasks.googleapis.com/tasks/v1"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
OK = 200


class GoogleTasks(TaskListsPort):
    """Google Tasks REST API v1 with an OAuth refresh token (scope tasks)."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._token = ""
        self._expires = 0.0
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        return self._session

    async def _access_token(self) -> str:
        if time.monotonic() < self._expires:
            return self._token
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        async with self._http().post(TOKEN_URL, data=data) as res:
            if res.status != OK:
                raise ListError(f"google token refresh failed: {res.status}")
            body = await res.json()
        self._token = body["access_token"]
        self._expires = time.monotonic() + body["expires_in"] - 30
        return self._token

    async def _call(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        body: object = None,
    ) -> dict[str, Any]:
        try:
            headers = {"Authorization": f"Bearer {await self._access_token()}"}
            async with self._http().request(
                method, API + path, params=params, json=body, headers=headers
            ) as res:
                data: dict[str, Any] = (
                    await res.json() if res.content_type == "application/json" else {}
                )
                status = res.status
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ListError("google tasks unreachable") from exc
        if status >= 400:  # noqa: PLR2004
            raise ListError(f"google tasks {status}")
        return data

    async def _lists(self) -> dict[str, str]:
        # ponytail: first page only (100 lists); follow nextPageToken if that ever bites
        data = await self._call("GET", "/users/@me/lists")
        return {x["title"]: x["id"] for x in data.get("items", [])}

    async def _list_id(self, title: str) -> str:
        ids = await self._lists()
        if title not in ids:
            raise ListError(f"lista desconhecida: {title!r}")
        return urllib.parse.quote(ids[title], safe="")

    async def lists(self) -> tuple[str, ...]:
        return tuple(await self._lists())

    async def items(self, list_title: str) -> tuple[ListItem, ...]:
        lid = await self._list_id(list_title)
        # ponytail: first page only (100 open tasks); follow nextPageToken if that ever bites
        data = await self._call(
            "GET", f"/lists/{lid}/tasks", {"showCompleted": "false", "maxResults": "100"}
        )
        return tuple(ListItem(x["id"], x.get("title", "")) for x in data.get("items", []))

    async def add(self, list_title: str, title: str) -> ListItem:
        lid = await self._list_id(list_title)
        data = await self._call("POST", f"/lists/{lid}/tasks", body={"title": title})
        return ListItem(data["id"], title)

    async def complete(self, list_title: str, item_id: str) -> None:
        lid = await self._list_id(list_title)
        path = f"/lists/{lid}/tasks/{urllib.parse.quote(item_id, safe='')}"
        await self._call("PATCH", path, body={"status": "completed"})

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
