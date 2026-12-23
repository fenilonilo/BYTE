from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING, cast
from urllib.parse import quote

import aiohttp
import yarl

from app.domain.exceptions import ParcelSourceError, StateError
from app.domain.parcels import Attribution, ParcelStatus, QuotaState, Sighting
from app.ports.parcels import ParcelSourcePort

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import SecretStr

    from app.domain.parcels import Parcel
    from app.ports.logger import LoggerPort
    from app.ports.state import StatePort

URL = "https://api.pacotevicio.dev/v1/track/"
TIMEOUT = 10.0
RUN_SECONDS = 15.0  # no request starts later: the service drops a whole reading at 30 s
MAX_BYTES = 256_000
PER_MINUTE = 8  # theirs is 10
PER_DAY = 30
PER_30_DAYS = 950  # theirs is 1,000 a period
EVERY = timedelta(hours=6)
OUT_EVERY = timedelta(hours=2)
MISSING_EVERY = timedelta(hours=12)
GIVE_UP_AFTER = timedelta(days=10)
MAX_REST = 86_400
MIN_REST = 60
_WINDOW = timedelta(days=30)
_KEY = "pacotevicio"
_CPF_NOTE = "a transportadora pede CPF; acompanhe pelo site"
_PICKUP = "available_for_pickup"
_PICKUP_NOTE = "aguardando retirada"
_STATUS = {
    "pending": ParcelStatus.PEDIDO,
    "collected": ParcelStatus.ENVIADO,
    "in_transit": ParcelStatus.EM_TRANSITO,
    "out_for_delivery": ParcelStatus.SAIU_PARA_ENTREGA,
    _PICKUP: ParcelStatus.SAIU_PARA_ENTREGA,
    "delivered": ParcelStatus.ENTREGUE,
    "exception": ParcelStatus.PROBLEMA,
    "returned": ParcelStatus.PROBLEMA,
    "tax": ParcelStatus.PROBLEMA,
}


@dataclass(slots=True)
class _Ledger:
    """What must survive a restart so the budget is not spent twice."""

    sent: list[datetime] = field(default_factory=list[datetime])  # the last 30 days
    asked: dict[str, datetime] = field(default_factory=dict[str, datetime])
    missing: dict[str, datetime] = field(default_factory=dict[str, datetime])  # first 404
    dropped: set[str] = field(default_factory=set[str])
    rest_until: datetime | None = None

    def room(self, now: datetime) -> int:
        """Requests the day and the 30 days still allow."""
        today = sum(t.astimezone(now.tzinfo).date() == now.date() for t in self.sent)
        return max(0, min(PER_DAY - today, PER_30_DAYS - len(self.sent)))

    def keep(self, codes: set[str]) -> bool:
        """Forgets the codes no longer listed; True when it did."""
        before = (len(self.asked), len(self.missing), len(self.dropped))
        self.asked = {c: t for c, t in self.asked.items() if c in codes}
        self.missing = {c: t for c, t in self.missing.items() if c in codes}
        self.dropped &= codes
        return before != (len(self.asked), len(self.missing), len(self.dropped))

    def due(self, parcel: Parcel, now: datetime) -> bool:
        if parcel.status is ParcelStatus.ENTREGUE or parcel.code in self.dropped:
            return False
        last = self.asked.get(parcel.code)
        if last is None:
            return True
        out = parcel.status is ParcelStatus.SAIU_PARA_ENTREGA and _PICKUP_NOTE not in parcel.note
        every = MISSING_EVERY if parcel.code in self.missing else OUT_EVERY if out else EVERY
        return now - last >= every

    def to_value(self) -> dict[str, object]:
        return {
            "sent": [t.isoformat() for t in self.sent],
            "asked": {c: t.isoformat() for c, t in self.asked.items()},
            "missing": {c: t.isoformat() for c, t in self.missing.items()},
            "dropped": sorted(self.dropped),
            "rest_until": None if self.rest_until is None else self.rest_until.isoformat(),
        }


def _ledger(raw: dict[str, object], now: datetime) -> _Ledger:
    """Raises on any shape but its own: a guess would be a fresh budget."""
    if not raw:
        return _Ledger()
    sent = [datetime.fromisoformat(t) for t in cast("list[str]", raw["sent"])]
    until = cast("str | None", raw["rest_until"])
    times = {
        name: {c: datetime.fromisoformat(t) for c, t in cast("dict[str, str]", raw[name]).items()}
        for name in ("asked", "missing")
    }
    return _Ledger(
        [t for t in sent if now - t < _WINDOW],
        times["asked"],
        times["missing"],
        set(cast("list[str]", raw["dropped"])),
        None if until is None else datetime.fromisoformat(until),
    )


def _when(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    # a naive time would break the sorting of every source's news
    return parsed if parsed.tzinfo else None


def _object(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _eta(value: object) -> date | None:
    day = _object(value).get("to_date")
    try:
        return date.fromisoformat(day) if isinstance(day, str) else None
    except ValueError:
        return None


def _json(body: bytes) -> dict[str, object]:
    try:
        return _object(json.loads(body))
    except (ValueError, RecursionError):
        return {}


def _sightings(data: dict[str, object], parcel: Parcel, now: datetime) -> list[Sighting]:
    if "status" not in data:
        raise ParcelSourceError("unreadable tracking answer")
    word, events = data["status"], data.get("events")
    # their first event is an advert with status unknown: its time is not news
    real = [
        e
        for e in map(_object, cast("list[object]", events) if isinstance(events, list) else [])
        if e.get("status") != "unknown"
    ]
    at = (
        _when(data.get("status_updated_at"))
        or _when(data.get("delivered_at"))
        or (_when(real[-1].get("timestamp")) if real else None)
    )
    eta = _eta(data.get("estimated_delivery"))
    if at is None:
        unknown = ParcelStatus.DESCONHECIDO
        return [Sighting(_KEY, unknown, now, code=parcel.code, eta=eta)] if eta else []
    unknown = ParcelStatus.DESCONHECIDO
    status = _STATUS.get(word, unknown) if isinstance(word, str) else unknown
    note = _PICKUP_NOTE if word == _PICKUP else ""
    return [Sighting(_KEY, status, at, code=parcel.code, eta=eta, note=note)]


def _rest_until(
    code: object, retry_after: str | None, status: int, now: datetime
) -> datetime | None:
    seconds = (retry_after or "").strip()
    if code != "quota_exceeded" and seconds.isascii() and seconds.isdigit():
        return now + timedelta(seconds=max(MIN_REST, min(int(seconds[:9]), MAX_REST)))
    if status != HTTPStatus.TOO_MANY_REQUESTS:
        return None
    return datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo)


class PacoteVicioTracker(ParcelSourcePort):
    """PacoteVício's free plan: one code a request, on a budget kept in the state."""

    name = _KEY
    attribution = Attribution("Rastreio fornecido por PacoteVicio.dev", "https://pacotevicio.dev")

    def __init__(
        self, key: SecretStr, state: StatePort, log: LoggerPort, url: str | None = None
    ) -> None:
        self._key = key
        self._state = state
        self._log = log
        self._url = url or URL
        self._refused = False  # a 401: no retry until the restart
        self._session: aiohttp.ClientSession | None = None

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def status(self, now: datetime) -> QuotaState:
        ledger = await self._load(now)
        until = ledger.rest_until
        return QuotaState(
            self._refused,
            until if until and now < until else None,
            len(ledger.sent),
            not ledger.room(now),
        )

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        if self._refused:
            raise ParcelSourceError("pacotevicio refused the key")
        ledger = await self._load(now)
        if ledger.rest_until and now < ledger.rest_until:
            raise ParcelSourceError("pacotevicio resting")
        listed = {p.code: p for p in parcels if p.code}
        if ledger.keep(set(listed)):
            try:
                await self._save(ledger)
            except StateError as exc:
                raise ParcelSourceError("pacotevicio counters not saved") from exc
        oldest = datetime.min.replace(tzinfo=UTC)
        due = sorted(
            (p for p in listed.values() if ledger.due(p, now)),
            key=lambda p: (
                p.status is not ParcelStatus.SAIU_PARA_ENTREGA,
                ledger.asked.get(p.code, oldest),
            ),
        )
        if due and not ledger.room(now):
            raise ParcelSourceError("pacotevicio budget spent")
        recent = sum(now - t < timedelta(minutes=1) for t in ledger.sent)
        return await self._run(
            due[: min(ledger.room(now), max(0, PER_MINUTE - recent))], ledger, now
        )

    async def _run(self, due: Sequence[Parcel], ledger: _Ledger, now: datetime) -> list[Sighting]:
        found: list[Sighting] = []
        read = 0
        deadline = time.monotonic() + RUN_SECONDS
        for parcel in due:
            if time.monotonic() >= deadline:
                break
            try:
                ledger.sent.append(now)
                ledger.asked[parcel.code] = now
                await self._save(ledger)  # recorded before it is sent
                try:
                    found += await self._ask(parcel, ledger, now)
                    read += 1
                finally:
                    await self._save(ledger)
            except Exception as exc:
                if not read:
                    raise ParcelSourceError("pacotevicio could not be read") from exc
                # what was already read was paid for: keep it
                self._log.warning("parcels.tracker_failed", error=type(exc).__name__)
                break
        return found

    async def _ask(self, parcel: Parcel, ledger: _Ledger, now: datetime) -> list[Sighting]:
        status, retry_after, body = await self._get(parcel.code)
        data = _json(body)
        if status == HTTPStatus.OK:
            ledger.missing.pop(parcel.code, None)
            return _sightings(data, parcel, now)
        code = _object(data.get("error")).get("code")
        if status == HTTPStatus.UNAUTHORIZED:
            self._refused = True
        elif status in (HTTPStatus.TOO_MANY_REQUESTS, HTTPStatus.SERVICE_UNAVAILABLE):
            ledger.rest_until = _rest_until(code, retry_after, status, now)
        elif (
            status == HTTPStatus.UNPROCESSABLE_ENTITY and code == "document_required"
        ):  # their CPF is never sent
            ledger.dropped.add(parcel.code)
            return [Sighting(_KEY, parcel.status, parcel.updated, code=parcel.code, note=_CPF_NOTE)]
        elif status == HTTPStatus.BAD_REQUEST and code == "invalid_tracking_code":
            ledger.dropped.add(parcel.code)
            return []
        elif (status, code) in (
            (HTTPStatus.NOT_FOUND, "tracking_not_found"),
            (422, "courier_not_detected"),
        ):
            if now - ledger.missing.setdefault(parcel.code, now) >= GIVE_UP_AFTER:
                ledger.dropped.add(parcel.code)
            return []
        raise ParcelSourceError(f"pacotevicio answered {status}")

    async def _get(self, code: str) -> tuple[int, str | None, bytes]:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        url = yarl.URL(self._url + quote(code, safe=""), encoded=True)
        body = bytearray()
        try:
            async with self._session.get(
                url,
                headers={"X-API-Key": self._key.get_secret_value()},
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
            ) as res:
                async for chunk in res.content.iter_chunked(8192):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise ParcelSourceError("pacotevicio answer too large")
                return res.status, res.headers.get("Retry-After"), bytes(body)
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ParcelSourceError("pacotevicio unreachable") from exc

    async def _load(self, now: datetime) -> _Ledger:
        try:
            return _ledger(await self._state.read(_KEY), now)
        except (StateError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ParcelSourceError("pacotevicio counters unreadable") from exc

    async def _save(self, ledger: _Ledger) -> None:
        await self._state.write(_KEY, ledger.to_value())
