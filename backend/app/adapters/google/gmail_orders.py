"""The order e-mails of three stores, read with a login that can only read mail.

A body is parsed in memory and dropped; only what `Sighting` holds is kept. No model sees it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, ClassVar, cast

import aiohttp

from app.adapters.google.mail_sender import STORES, sender_store
from app.adapters.web.public_page import html_text
from app.domain.exceptions import ParcelSourceError, StateError
from app.domain.parcels import MailboxState, ParcelStatus, Sighting
from app.domain.store_emails import parse_store_email
from app.ports.parcels import ParcelSourcePort

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import SecretStr

    from app.domain.parcels import Parcel
    from app.ports.logger import LoggerPort
    from app.ports.state import StatePort

API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
TIMEOUT = 6.0
RUN_SECONDS = 15.0  # no message is started later: the service drops a whole reading at 30 s
PER_RUN = 25
WINDOW = 500  # ids listed, and ids remembered as read
FAILURES = 3  # in one run, then Google is left alone until the next
MAX_ANSWER = 2_000_000
MAX_BODY = 200_000
PENDING = timedelta(hours=24)  # news the service may have failed to record is given again
UNKNOWN_FOR = timedelta(days=30)
_KEY = "gmail"
_QUERY = "newer_than:30d from:({})".format(" OR ".join(d for ds in STORES.values() for d in ds))
_HEADERS = ("From", "Subject", "Authentication-Results", "Date")


_News = tuple[datetime, Sighting]  # given again until then


@dataclass(slots=True)
class _Ledger:
    since: datetime | None = None  # the first reading: mail older than it is not news
    read_at: datetime | None = None
    seen: list[str] = field(default_factory=list[str])
    unknown: list[datetime] = field(default_factory=list[datetime])
    pending: list[_News] = field(default_factory=list["_News"])

    def to_value(self) -> dict[str, object]:
        return {
            "since": self.since and self.since.isoformat(),
            "read_at": self.read_at and self.read_at.isoformat(),
            "seen": self.seen[-WINDOW:],
            "unknown": [t.isoformat() for t in self.unknown[-WINDOW:]],
            "pending": [_encode(until, s) for until, s in self.pending],
        }


def _encode(until: datetime, seen: Sighting) -> dict[str, object]:
    return {
        "until": until.isoformat(),
        "store": seen.store,
        "order": seen.order,
        "code": seen.code,
        "product": seen.product,
        "status": seen.status.value,
        "at": seen.at.isoformat(),
        "eta": seen.eta and seen.eta.isoformat(),
        "silent": seen.silent,
    }


def _decode(raw: dict[str, object]) -> tuple[datetime, Sighting]:
    text = cast("dict[str, str]", raw)
    seen = Sighting(
        _KEY,
        ParcelStatus(text["status"]),
        datetime.fromisoformat(text["at"]),
        store=text["store"],
        order=text["order"],
        code=text["code"],
        product=text["product"],
        eta=date.fromisoformat(text["eta"]) if text["eta"] else None,
        silent=bool(raw["silent"]),
    )
    return datetime.fromisoformat(text["until"]), seen


def _ledger(raw: dict[str, object]) -> _Ledger:
    """Raises on any shape but its own."""
    if not raw:
        return _Ledger()
    since, read_at = cast("str | None", raw["since"]), cast("str | None", raw["read_at"])
    return _Ledger(
        datetime.fromisoformat(since) if since else None,
        datetime.fromisoformat(read_at) if read_at else None,
        list(cast("list[str]", raw["seen"])),
        [datetime.fromisoformat(t) for t in cast("list[str]", raw["unknown"])],
        [_decode(p) for p in cast("list[dict[str, object]]", raw["pending"])],
    )


def _held(seen: Sighting, parcels: Sequence[Parcel]) -> bool:
    return any(
        (p.store, p.order.upper()) == (seen.store, seen.order)
        and _KEY in p.sources
        and p.updated >= seen.at
        for p in parcels
    )


def _find(part: dict[str, object], mime: str) -> str:
    """The first body of this type, decoded; "" when there is none."""
    if part.get("mimeType") == mime:
        data = cast("dict[str, str]", part.get("body", {})).get("data", "")
        if data:
            raw = base64.urlsafe_b64decode(data[: MAX_BODY * 2] + "==")
            return raw[:MAX_BODY].decode(errors="replace")
    for inner in cast("list[dict[str, object]]", part.get("parts", [])):
        if found := _find(inner, mime):
            return found
    return ""


def _text(payload: dict[str, object]) -> str:
    return _find(payload, "text/plain") or html_text(_find(payload, "text/html"))


class GmailOrders(ParcelSourcePort):
    name = _KEY
    follows_codes: ClassVar[bool] = False

    def __init__(
        self,
        client_id: str,
        client_secret: SecretStr,
        refresh_token: SecretStr,
        state: StatePort,
        log: LoggerPort,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._state = state
        self._log = log
        self._refused = ""  # "token" stays until the restart; "api" until a reading works
        self._failing = False
        self._token = ""
        self._expires = 0.0
        self._session: aiohttp.ClientSession | None = None

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def status(self, now: datetime) -> MailboxState:
        ledger = await self._load()
        unknown = sum(now - t < UNKNOWN_FOR for t in ledger.unknown)
        return MailboxState(self._refused, self._failing, ledger.read_at, unknown)

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        if self._refused == "token":
            raise ParcelSourceError("gmail login refused")
        try:
            found = await self._read(parcels, now)
        except BaseException:  # the service's time limit included
            self._failing = True
            raise
        self._failing, self._refused = False, ""
        return found

    async def _read(self, parcels: Sequence[Parcel], now: datetime) -> list[Sighting]:
        deadline = time.monotonic() + RUN_SECONDS
        ledger = await self._load()
        ledger.since = ledger.since or now
        ledger.pending = [(u, s) for u, s in ledger.pending if now < u]
        ledger.unknown = [t for t in ledger.unknown if now - t < UNKNOWN_FOR]
        found = [s for _, s in ledger.pending if not _held(s, parcels)]
        ids = await self._list()
        read = set(ledger.seen)
        fresh = [i for i in reversed(ids) if i not in read][:PER_RUN]  # oldest first
        handled = failed = 0
        for mid in fresh:
            if time.monotonic() >= deadline or failed >= FAILURES:
                break
            try:
                news = await self._open(mid, ledger, now)
            except ParcelSourceError as exc:  # stays unread
                failed += 1
                self._log.warning("parcels.mail_unread", error=type(exc).__name__)
                continue
            handled += 1
            ledger.seen.append(mid)
            if news is not None:
                ledger.pending.append((now + PENDING, news))
                found.append(news)
            await self._save(ledger)
        if failed and not handled:
            raise ParcelSourceError("gmail messages could not be read")
        ledger.read_at = now
        await self._save(ledger)
        if handled:
            self._log.info("parcels.mail_read", count=handled)
        return found

    async def _open(self, mid: str, ledger: _Ledger, now: datetime) -> Sighting | None:
        """One message, handled whatever it holds; ParcelSourceError when Google did not say."""
        headers: list[tuple[str, str]] = [("format", "metadata")]
        headers += [("metadataHeaders", h) for h in _HEADERS]
        meta = await self._get(f"/{mid}", headers)
        if meta is None:
            return None
        try:
            sent = datetime.fromtimestamp(int(str(meta["internalDate"])) / 1000, now.tzinfo)
            top = cast("dict[str, list[dict[str, str]]]", meta["payload"])["headers"]
            store = sender_store(top)
            subject = next((h["value"] for h in top if h["name"].lower() == "subject"), "")
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            return self._unknown(ledger, now)
        if store is None:
            return self._unknown(ledger, sent)
        full = await self._get(f"/{mid}", [("format", "full")])
        if full is None:
            return self._unknown(ledger, sent)
        try:
            payload = cast("dict[str, object]", full["payload"])
            text = await asyncio.to_thread(_text, payload)
            news = await asyncio.to_thread(
                parse_store_email, store, subject, text, at=sent, source=_KEY
            )
        except Exception as exc:  # whatever a hostile message raises, it must not block the queue
            self._log.warning("parcels.mail_unreadable", error=type(exc).__name__)
            news = None
        if news is None:
            return self._unknown(ledger, sent)
        assert ledger.since is not None
        return Sighting(
            _KEY,
            news.status,
            news.at,
            store=news.store,
            order=news.order,
            code=news.code,
            product=news.product,
            eta=news.eta,
            silent=sent <= ledger.since,
        )

    def _unknown(self, ledger: _Ledger, sent: datetime) -> None:
        ledger.unknown.append(sent)

    async def _list(self) -> list[str]:
        data = await self._get("", [("q", _QUERY), ("maxResults", str(WINDOW))])
        if data is None:
            raise ParcelSourceError("gmail listing unreadable")
        try:
            return [m["id"] for m in cast("list[dict[str, str]]", data.get("messages", []))]
        except (KeyError, TypeError) as exc:
            raise ParcelSourceError("gmail listing unreadable") from exc

    async def _get(self, path: str, params: list[tuple[str, str]]) -> dict[str, object] | None:
        """None for what asking again will not change (gone, too large, not JSON)."""
        headers = {"Authorization": f"Bearer {await self._access_token()}"}
        status, body = await self._request("GET", API + path, params=params, headers=headers)
        if status == HTTPStatus.FORBIDDEN:  # API off or scope missing; also a rate limit
            self._refused = "api"
        elif status == HTTPStatus.UNAUTHORIZED:
            self._expires = 0.0
        if status in (401, 403, 429) or status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise ParcelSourceError(f"gmail answered {status}")
        if status != HTTPStatus.OK or len(body) > MAX_ANSWER:
            return None
        try:
            data: object = json.loads(body)
        except (ValueError, RecursionError):
            return None
        return cast("dict[str, object]", data) if isinstance(data, dict) else None

    async def _access_token(self) -> str:
        if time.monotonic() < self._expires:
            return self._token
        form = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token.get_secret_value(),
            "client_id": self._client_id,
            "client_secret": self._client_secret.get_secret_value(),
        }
        status, body = await self._request("POST", TOKEN_URL, data=form)
        if status in (HTTPStatus.BAD_REQUEST, HTTPStatus.UNAUTHORIZED):  # expired or revoked
            self._refused = "token"
        try:
            if status != HTTPStatus.OK:
                raise ParcelSourceError(f"gmail token refresh failed: {status}")
            data = json.loads(body)
            self._token = str(data["access_token"])
            self._expires = time.monotonic() + int(data["expires_in"]) - 30
        except (ValueError, KeyError, TypeError) as exc:
            raise ParcelSourceError("gmail token answer unreadable") from exc
        return self._token

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: list[tuple[str, str]] | None = None,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, bytes]:
        """The body is read up to one byte past the cap, so a longer one can be told apart."""
        if self._session is None:
            self._session = aiohttp.ClientSession()
        body = bytearray()
        try:
            async with self._session.request(
                method,
                url,
                params=params,
                data=data,
                headers=headers,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
            ) as res:
                async for chunk in res.content.iter_chunked(16_384):
                    body += chunk
                    if len(body) > MAX_ANSWER:
                        break
                return res.status, bytes(body)
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ParcelSourceError("gmail unreachable") from exc

    async def _load(self) -> _Ledger:
        try:
            return _ledger(await self._state.read(_KEY))
        except (StateError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ParcelSourceError("gmail state unreadable") from exc

    async def _save(self, ledger: _Ledger) -> None:
        try:
            await self._state.write(_KEY, ledger.to_value())
        except StateError as exc:
            raise ParcelSourceError("gmail state not saved") from exc
