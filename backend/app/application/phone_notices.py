"""The stores' notices forwarded by the owner's phone; title and text are dropped once read."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast

from app.domain.exceptions import ParcelTooSoonError, StateError, ToolArgumentError
from app.domain.parcels import SourceState, told_about
from app.domain.store_emails import parse_store_notice

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.application.parcels import ParcelService
    from app.ports.logger import LoggerPort
    from app.ports.state import StatePort

SOURCE = "notificacao"
MAX_AGE = timedelta(hours=24)  # older ones, sent again by the phone, must not be spoken
MAX_AHEAD = timedelta(minutes=5)  # the phone's clock
PER_HOUR = 60
UNKNOWN_FOR = timedelta(days=30)
MAX_UNKNOWN = 500
_KEY = "phone_notices"


def _digest(store: str, title: str, text: str) -> str:
    raw = json.dumps([store, title, text], ensure_ascii=False)
    return hashlib.sha256(raw.encode(errors="surrogatepass")).hexdigest()


class PhoneNotices:
    def __init__(
        self,
        parcels: ParcelService,
        state: StatePort,
        clock: Callable[[], datetime],
        log: LoggerPort,
    ) -> None:
        self._parcels = parcels
        self._state = state
        self._clock = clock
        self._log = log
        self._lock = asyncio.Lock()
        self._arrived: list[datetime] = []  # of the last hour
        # shortcut: repeats are remembered in memory, so a restart forgets them
        self._seen: dict[str, datetime] = {}
        self._loaded = False
        self._last: datetime | None = None
        self._unknown: list[datetime] = []

    async def take(self, store: str, title: str, text: str, at: datetime) -> None:
        """`at` is when the phone got it. Too old or ahead -> ToolArgumentError;
        more than 60 in an hour -> ParcelTooSoonError."""
        async with self._lock:
            now = self._clock()
            if not now - MAX_AGE <= at <= now + MAX_AHEAD:
                raise ToolArgumentError("aviso fora do prazo")
            self._arrived = [t for t in self._arrived if now - t < timedelta(hours=1)]
            if len(self._arrived) >= PER_HOUR:
                raise ParcelTooSoonError("muitos avisos; espere um pouco")
            self._arrived.append(now)
            await self._load()
            self._last = now
            self._seen = {k: t for k, t in self._seen.items() if now - t < MAX_AGE}
            key = _digest(store, title, text)
            if key not in self._seen:
                if not await self._read(store, title, text, min(at, now)):
                    self._unknown = [*self._unknown, now][-MAX_UNKNOWN:]
                # only after `record`: news that could not be stored may be sent again
                self._seen[key] = now
            await self._save()

    async def source(self) -> SourceState | None:
        """None until a first notice arrives."""
        await self._load()
        return None if self._last is None else SourceState(SOURCE, True, self._last)

    async def status(self, now: datetime) -> tuple[datetime | None, int]:
        """The last arrival and the notices of the last 30 days that told nothing."""
        await self._load()
        return self._last, sum(now - t < UNKNOWN_FOR for t in self._unknown)

    async def _read(self, store: str, title: str, text: str, at: datetime) -> bool:
        """False when it told nothing that can be used."""
        try:
            seen = parse_store_notice(store, title, text, at=at, source=SOURCE)
        except Exception as exc:  # whatever a hostile notice raises
            self._log.warning("parcels.notice_unreadable", error=type(exc).__name__)
            return False
        if seen is None:
            return False
        if not seen.order:
            listed = await self._parcels.visible()
            parcel = told_about(listed, store, seen.code, f"{title}\n{text}")
            if parcel is None:
                return False
            # named by what the parcel is already known by, so it can never make a new one
            seen = replace(seen, order=parcel.order, code=parcel.code, url=parcel.url, product="")
        await self._parcels.record([seen])
        return True

    async def _load(self) -> None:
        if self._loaded:
            return
        try:
            value = await self._state.read(_KEY)
            if self._loaded:  # someone else loaded meanwhile, and may have moved on
                return
            if value:
                self._last = datetime.fromisoformat(cast("str", value["last"]))
                self._unknown = [
                    datetime.fromisoformat(t) for t in cast("list[str]", value["unknown"])
                ]
        except (StateError, KeyError, TypeError, ValueError) as exc:  # only counts are lost
            self._log.warning("parcels.notice_state_failed", error=type(exc).__name__)
        self._loaded = True

    async def _save(self) -> None:
        assert self._last is not None
        value = {
            "last": self._last.isoformat(),
            "unknown": [t.isoformat() for t in self._unknown],
        }
        try:
            await self._state.write(_KEY, value)
        except StateError as exc:
            self._log.warning("parcels.notice_state_failed", error=type(exc).__name__)
