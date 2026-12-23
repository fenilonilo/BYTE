"""One list for every order: what a source saw, how it joins a parcel, what is worth saying."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from app.domain.briefing import MONTHS
from app.domain.diary import tidy
from app.domain.weather import fold

if TYPE_CHECKING:
    from collections.abc import Iterable

MANUAL = "manual"
UNREADABLE_PAGE = "não consigo ler essa página"
LOGIN_PAGE = "essa página pede login"
MAX_PARCELS = 200
MAX_PRODUCT = 80
MAX_STORE = 40
MAX_ORDER = 64
MAX_NOTE = 120
MAX_URL = 2000
MAX_SPOKEN = 5
MIN_NAME = 6  # a shorter product name is in too many notices
LIST_FOR = timedelta(days=14)  # a delivered parcel stays listed
KEEP_FOR = timedelta(days=60)  # and on file; a forgotten one is remembered
STALE_NEWS = timedelta(hours=24)
NOTICE_FOR = timedelta(hours=24)
QUIET_AFTER = timedelta(days=7)
LATE_AT = time(10)
STATUS_KINDS = frozenset({"out", "delivered", "problem"})
ALL_KINDS = STATUS_KINDS | {"late", "quiet"}

_LINK = re.compile(r"https?://\S+", re.IGNORECASE)
_CODE = re.compile(r"[A-Z0-9]{8,40}")
_CODE_DIGITS = 4
_POSTAL = re.compile(r"[A-Z]{2}(\s*[0-9]{3}){3}\s*[A-Z]{2}")  # "AB 123 456 789 BR"
_STORES = {"amazon": "da Amazon", "mercadolivre": "do Mercado Livre", "magalu": "do Magalu"}


class ParcelStatus(StrEnum):
    PEDIDO = "pedido"
    ENVIADO = "enviado"
    EM_TRANSITO = "em_transito"
    SAIU_PARA_ENTREGA = "saiu_para_entrega"
    ENTREGUE = "entregue"
    PROBLEMA = "problema"
    DESCONHECIDO = "desconhecido"


_RANK = {
    ParcelStatus.PEDIDO: 1,
    ParcelStatus.ENVIADO: 2,
    ParcelStatus.EM_TRANSITO: 3,
    ParcelStatus.SAIU_PARA_ENTREGA: 4,
    ParcelStatus.ENTREGUE: 5,
}
_WORDS = {
    ParcelStatus.PEDIDO: "pedido feito",
    ParcelStatus.ENVIADO: "enviada",
    ParcelStatus.EM_TRANSITO: "em trânsito",
    ParcelStatus.SAIU_PARA_ENTREGA: "saiu para entrega",
    ParcelStatus.ENTREGUE: "entregue",
    ParcelStatus.PROBLEMA: "com problema na entrega",
    ParcelStatus.DESCONHECIDO: "sem informação ainda",
}
# closest to arriving first; a problem is what the owner has to act on
_CLOSEST = (
    ParcelStatus.SAIU_PARA_ENTREGA,
    ParcelStatus.PROBLEMA,
    ParcelStatus.EM_TRANSITO,
    ParcelStatus.ENVIADO,
    ParcelStatus.PEDIDO,
    ParcelStatus.DESCONHECIDO,
    ParcelStatus.ENTREGUE,
)


@dataclass(frozen=True, slots=True)
class Sighting:
    """What one source saw. `at` is when the news happened (aware), not when it was read."""

    source: str
    status: ParcelStatus
    at: datetime
    store: str = ""
    order: str = ""
    code: str = ""
    url: str = ""
    product: str = ""
    eta: date | None = None
    note: str = ""
    silent: bool = False  # old mail read for the first time


@dataclass(frozen=True, slots=True)
class Parcel:
    id: str
    updated: datetime  # the last news
    store: str = ""
    product: str = ""
    order: str = ""
    code: str = ""
    url: str = ""
    status: ParcelStatus = ParcelStatus.DESCONHECIDO
    eta: date | None = None
    delivered_at: datetime | None = None
    announced: frozenset[str] = frozenset()
    sources: frozenset[str] = frozenset()
    label: str = ""  # what the owner calls it
    note: str = ""
    removed_at: datetime | None = None  # forgotten by the owner: kept only to stay away


@dataclass(frozen=True, slots=True)
class Notice:
    kind: str
    text: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Attribution:
    """What a source asks to be shown wherever its data is."""

    text: str
    url: str


@dataclass(frozen=True, slots=True)
class QuotaState:
    """A source with a request budget, as the diagnostics show it."""

    refused: bool  # the key was not accepted
    resting_until: datetime | None
    used: int  # requests in the last 30 days
    spent: bool  # no request left for now


@dataclass(frozen=True, slots=True)
class MailboxState:
    """The store e-mails, as the diagnostics show them."""

    refused: str  # "token": the login was not accepted; "api": access denied; "" is fine
    failing: bool  # the last reading failed
    read_at: datetime | None  # the last good one
    unknown: int  # store e-mails of the last 30 days that told nothing


@dataclass(frozen=True, slots=True)
class SourceState:
    name: str
    ok: bool = True
    checked_at: datetime | None = None  # the last good reading


def clean(text: str, limit: int) -> str:
    """Text from outside: no control characters, no links, one line."""
    return " ".join(_LINK.sub(" ", tidy(text, len(text))).split())[:limit].strip()


def _code(text: str) -> str:
    return "".join(text.split()).upper()


def _is_link(text: str) -> bool:
    if len(text) > MAX_URL or not text.isprintable() or " " in text:
        return False
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return False
    return bool(parts.hostname) and "@" not in parts.netloc and port in (None, 443)


def parse_value(text: str) -> tuple[str, str] | None:
    """("code", CODE) or ("url", link); None when it is neither, text around it included."""
    text = text.strip()
    if text.lower().startswith("https://"):
        return ("url", text) if _is_link(text) else None
    # only the postal shape may come with spaces: anything else spaced is a sentence
    if len(text.split()) > 1 and not _POSTAL.fullmatch(text.upper()):
        return None
    code = _code(text)
    enough = sum(c.isdigit() for c in code) >= _CODE_DIGITS
    valid = text.isascii() and _CODE.fullmatch(code) is not None and enough
    return ("code", code) if valid else None


def matches(parcels: Iterable[Parcel], sighting: Sighting) -> list[Parcel]:
    """Every parcel the sighting is about: by code, then by store and order, then by link."""
    listed = list(parcels)
    code, order = _code(sighting.code), clean(sighting.order, MAX_ORDER).upper()
    store = clean(sighting.store, MAX_STORE).casefold()
    found = [p for p in listed if code and p.code == code]
    ordered = [
        p
        for p in listed
        if store
        and order
        and (p.store.casefold(), p.order.upper()) == (store, order)
        and not (code and p.code and p.code != code)  # one order, two packages
    ]
    # without a code the news cannot say which package: joining them would lose a code
    if len({p.code for p in ordered if p.code}) > 1:
        ordered.sort(key=lambda p: p.removed_at is not None or p.status is ParcelStatus.ENTREGUE)
        del ordered[1:]
    found += ordered
    found += [p for p in listed if sighting.url and p.url == sighting.url]
    return list({p.id: p for p in found}.values())


def told_about(parcels: Iterable[Parcel], store: str, code: str, words: str) -> Parcel | None:
    """The listed parcel that news without an order number is about; None rather than a guess."""
    parcels = list(parcels)
    if code and (same := next((p for p in parcels if p.code == code), None)):
        return same
    mine = [p for p in parcels if p.store == store and not (code and p.code and p.code != code)]
    said = " ".join(fold(words).split())
    named = [
        p
        for p in mine
        if any(
            len(n) >= MIN_NAME and " ".join(fold(n).split()) in said for n in (p.product, p.label)
        )
    ]
    if len(named) == 1:
        return named[0]
    coming = [p for p in named or mine if p.status is not ParcelStatus.ENTREGUE]
    return coming[0] if len(coming) == 1 else None


def match(parcels: Iterable[Parcel], sighting: Sighting) -> Parcel | None:
    return next(iter(matches(parcels, sighting)), None)


def _advances(old: ParcelStatus, new: ParcelStatus) -> bool:
    if new is old or new is ParcelStatus.DESCONHECIDO:
        return False
    if new is ParcelStatus.PROBLEMA or old is ParcelStatus.DESCONHECIDO:
        return True
    if old is ParcelStatus.PROBLEMA:
        return new in (  # em_transito: a customs hold that ended
            ParcelStatus.EM_TRANSITO,
            ParcelStatus.SAIU_PARA_ENTREGA,
            ParcelStatus.ENTREGUE,
        )
    return old is not ParcelStatus.ENTREGUE and _RANK[new] > _RANK[old]


def merge(parcel: Parcel | None, sighting: Sighting) -> Parcel:
    """The parcel after this sighting; equal to the one given when it says nothing new."""
    if parcel is None:
        parcel = Parcel(secrets.token_hex(8), updated=sighting.at)
    unknown = parcel.status is ParcelStatus.DESCONHECIDO
    older = not unknown and sighting.at < parcel.updated
    status = parcel.status
    if not older and _advances(status, sighting.status):
        status = sighting.status
    changed = status is not parcel.status
    current = not older and sighting.status is status and status is not ParcelStatus.DESCONHECIDO
    updated, note, delivered_at = parcel.updated, parcel.note, parcel.delivered_at
    said = clean(sighting.note, MAX_NOTE)
    if current:
        updated = sighting.at if unknown else max(updated, sighting.at)
    if changed:
        note = said
        delivered_at = sighting.at if status is ParcelStatus.ENTREGUE else None
    elif said and not older and sighting.status is status:
        note = said
    announced = parcel.announced
    if changed and status is ParcelStatus.PROBLEMA:
        announced -= {"out", "delivered"}  # no longer true: it can be said again
    elif changed and parcel.status is ParcelStatus.PROBLEMA:
        announced -= {"problem"}
    return replace(
        parcel,
        store=parcel.store or clean(sighting.store, MAX_STORE),
        order=parcel.order or clean(sighting.order, MAX_ORDER),
        product=parcel.product or clean(sighting.product, MAX_PRODUCT),
        code=parcel.code or _code(sighting.code),
        url=parcel.url or sighting.url[:MAX_URL],
        status=status,
        eta=sighting.eta if sighting.eta and (parcel.eta is None or not older) else parcel.eta,
        updated=updated,
        note=note,
        delivered_at=delivered_at,
        announced=announced,
        sources=parcel.sources | {sighting.source},
    )


def combine(kept: Parcel, other: Parcel) -> Parcel:
    """Two parcels that turned out to be one; `kept` keeps its id."""
    news = Sighting(
        next(iter(other.sources), MANUAL),
        other.status,
        other.updated,
        store=other.store,
        order=other.order,
        code=other.code,
        url=other.url,
        product=other.product,
        eta=other.eta,
        note=other.note,
    )
    joined = merge(kept, news)
    return replace(
        joined,
        announced=joined.announced | other.announced,
        sources=kept.sources | other.sources,
        label=kept.label or other.label,
    )


def _local_midnight_after(at: datetime, now: datetime) -> datetime:
    day = at.astimezone(now.tzinfo).date() + timedelta(days=1)
    return datetime.combine(day, time(), now.tzinfo)


def _subject(parcel: Parcel) -> str:
    if name := parcel.label or parcel.product:
        return f"Sua encomenda, {name},"
    if parcel.store:
        return f"Sua encomenda {_STORES.get(parcel.store, f'da loja {parcel.store}')}"
    return "Sua encomenda"


def due_notices(parcel: Parcel, now: datetime) -> tuple[Notice, ...]:
    """What is true now and was not said yet; an `expires_at` already past is not worth saying."""
    status, later = parcel.status, now + NOTICE_FOR
    open_ = status is not ParcelStatus.ENTREGUE
    out = "está aguardando retirada" if "retirada" in parcel.note else "saiu para entrega"
    checks = (
        (
            "out",
            status is ParcelStatus.SAIU_PARA_ENTREGA,
            out,
            _local_midnight_after(parcel.updated, now),
        ),
        ("delivered", not open_, "foi entregue", later),
        ("problem", status is ParcelStatus.PROBLEMA, "teve um problema na entrega", later),
        (
            "late",
            open_
            and parcel.eta is not None
            and now >= datetime.combine(parcel.eta + timedelta(days=1), LATE_AT, now.tzinfo),
            "passou da data prometida",
            later,
        ),
        (
            "quiet",
            # typed by hand and followed by nothing: Byte cannot know there is no news
            open_ and bool(parcel.sources - {MANUAL}) and now - parcel.updated >= QUIET_AFTER,
            "está há 7 dias sem novidade",
            later,
        ),
    )
    return tuple(
        Notice(kind, f"{_subject(parcel)} {words}.", expires)
        for kind, due, words, expires in checks
        if due and kind not in parcel.announced
    )


def name(parcel: Parcel) -> str:
    """For lists. A product name comes from outside: quoted, so it reads as data."""
    if said := (parcel.label or parcel.product).replace('"', ""):
        return f'"{said}"'
    if parcel.store:
        return f"encomenda {_STORES.get(parcel.store, f'da loja {parcel.store}')}"
    return "encomenda"


def _day_words(day: date) -> str:
    return f"{day.day} de {MONTHS[day.month - 1]}"


def status_words(parcel: Parcel) -> str:
    words = _WORDS[parcel.status]
    if parcel.note:
        words += f", {parcel.note}"
    if parcel.eta and parcel.status is not ParcelStatus.ENTREGUE:
        words += f", previsto para {_day_words(parcel.eta)}"
    return words


def closest_first(parcels: Iterable[Parcel]) -> list[Parcel]:
    return sorted(
        parcels,
        key=lambda p: (_CLOSEST.index(p.status), p.eta or date.max, -p.updated.timestamp()),
    )


def arrives_today(parcel: Parcel, today: date) -> bool:
    return parcel.status is ParcelStatus.SAIU_PARA_ENTREGA or (
        parcel.eta == today and parcel.status is not ParcelStatus.ENTREGUE
    )


def day_line(parcels: Iterable[Parcel], today: date) -> str | None:
    due = [p for p in parcels if arrives_today(p, today)]
    if not due:
        return None
    dated, spoken = f"previsto para {_day_words(today)}", "previsto para hoje"
    said = "; ".join(
        f"{name(p)}, {status_words(p).replace(dated, spoken)}" for p in due[:MAX_SPOKEN]
    )
    return f"Encomendas de hoje: {said}."
