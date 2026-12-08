"""Phone notifications through Firebase Cloud Messaging: only an opaque id crosses Google.

The phone gets `{id, link, priority}` and fetches the notice's text from Byte over Tailscale."""

from __future__ import annotations

import json
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import aiohttp
import jwt

from app.ports.push import PushPort

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL
GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"
HTTP_TIMEOUT = 5.0
TOKEN_LIFETIME = 3600
RENEW_BEFORE = 300
MAX_NOTICES = 50
MAX_PHONES = 5
TTL = "86400s"
OK = 200
UNAUTHORIZED = 401
GONE = 404  # FCM's UNREGISTERED: the app was removed or its token rotated


@dataclass(frozen=True, slots=True)
class Notice:
    id: str
    title: str
    body: str
    priority: str
    link: str | None
    at: float


@dataclass(frozen=True, slots=True)
class ServiceAccount:
    project: str
    email: str
    private_key: str
    token_uri: str


def read_key(path: Path) -> ServiceAccount:
    """The service-account key Firebase hands out; the message never carries its content."""
    try:
        raw = cast("dict[str, object]", json.loads(path.read_text()))
        return ServiceAccount(
            str(raw["project_id"]),
            str(raw["client_email"]),
            str(raw["private_key"]),
            str(raw.get("token_uri") or DEFAULT_TOKEN_URI),
        )
    except (ValueError, KeyError, TypeError):
        raise ValueError("chave do Firebase inválida") from None


class FirebasePush(PushPort):
    """Keeps the recent notices for the phone to fetch and the phones' FCM tokens on disk."""

    def __init__(
        self,
        account: ServiceAccount,
        phones_path: Path,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._account = account
        self._phones_path = phones_path
        self._clock = clock
        self._notices: OrderedDict[str, Notice] = OrderedDict()
        self._phones: list[str] = self._load_phones()
        self._access: tuple[str, float] | None = None
        self._session: aiohttp.ClientSession | None = None

    def register(self, token: str) -> None:
        """The newest phones win; a phone that registers again moves to the end."""
        self._phones = [*(p for p in self._phones if p != token), token][-MAX_PHONES:]
        self._save_phones()

    def notice(self, notice_id: str) -> Notice | None:
        return self._notices.get(notice_id)

    async def send(self, title: str, body: str, priority: str, link: str | None = None) -> bool:
        notice = Notice(secrets.token_urlsafe(12), title, body, priority, link, self._clock())
        self._notices[notice.id] = notice
        while len(self._notices) > MAX_NOTICES:
            self._notices.popitem(last=False)
        if not self._phones:
            return False
        try:
            access = await self._token()
            delivered = False
            for phone in list(self._phones):
                status = await self._post(access, phone, notice)
                delivered |= status == OK
                if status == GONE:
                    self._phones.remove(phone)
                    self._save_phones()
                elif status == UNAUTHORIZED:
                    self._access = None
        except (aiohttp.ClientError, OSError, ValueError, jwt.PyJWTError):
            return False
        return delivered

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT))
        return self._session

    async def _token(self) -> str:
        now = self._clock()
        if self._access is not None and now < self._access[1] - RENEW_BEFORE:
            return self._access[0]
        account = self._account
        claims = {
            "iss": account.email,
            "scope": SCOPE,
            "aud": account.token_uri,
            "iat": int(now),
            "exp": int(now) + TOKEN_LIFETIME,
        }
        assertion = jwt.encode(claims, account.private_key, algorithm="RS256")
        data = {"grant_type": GRANT, "assertion": assertion}
        async with self._http().post(account.token_uri, data=data) as response:
            if response.status != OK:
                raise ValueError("token do Firebase recusado")
            reply = cast("dict[str, object]", await response.json())
        token = str(reply["access_token"])
        lifetime = float(cast("float", reply.get("expires_in", TOKEN_LIFETIME)))
        self._access = (token, now + lifetime)
        return token

    async def _post(self, access: str, phone: str, notice: Notice) -> int:
        message = {
            "message": {
                "token": phone,
                "data": {"id": notice.id, "link": notice.link or "", "priority": notice.priority},
                "android": {"priority": "HIGH", "ttl": TTL},
            }
        }
        url = SEND_URL.format(project=self._account.project)
        headers = {"Authorization": f"Bearer {access}"}
        async with self._http().post(url, json=message, headers=headers) as response:
            return response.status

    def _load_phones(self) -> list[str]:
        try:
            return [str(p) for p in cast("list[object]", json.loads(self._phones_path.read_text()))]
        except (OSError, ValueError, TypeError):
            return []

    def _save_phones(self) -> None:
        self._phones_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._phones_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._phones))
        tmp.replace(self._phones_path)
