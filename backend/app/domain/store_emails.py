"""What a store's e-mail (or phone notice) says about an order, or nothing. Never a guess.

The status comes from the subject only: bodies carry progress bars, footers and "cancel" links.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

from app.domain.briefing import MONTHS
from app.domain.parcels import MAX_PRODUCT, ParcelStatus, Sighting, clean, parse_value

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

_NO_NEWS = re.compile(
    r"\?|cancel|reembols|estorn|devolu|avali|opini|nota fiscal|\boferta|desconto|cupom|promo"
)
_PROBLEM = re.compile(
    r"não (?:foi entregue|foi possível entregar|conseguimos entregar)|tentativa de entrega"
    r"|problema (?:na|com a|com sua) entrega"
)
_PENDING = re.compile(r"\bainda\b")
_NOT_YET = re.compile(r"\b(?:não|quando)\b")
# handed to a carrier or left at a counter is not delivered to the owner
_ELSEWHERE = r"(?!\s+(?:a|à|às|ao|aos|para|no ponto|na agência)\b)"
_STATUSES = tuple(
    (status, re.compile(pattern))
    for status, pattern in (
        (ParcelStatus.SAIU_PARA_ENTREGA, r"\bsaiu para (?:a )?entrega\b|\bem rota de entrega\b"),
        (
            ParcelStatus.ENTREGUE,
            r"(?:\bfoi entregue\b|^entregue\b|\b(?:pedido|pacote) entregue\b"
            r"|\bentregamos (?:o )?(?:seu )?(?:pedido|pacote)\b)" + _ELSEWHERE,
        ),
        (ParcelStatus.EM_TRANSITO, r"\ba caminho\b|\bem trânsito\b"),
        (
            ParcelStatus.ENVIADO,
            r"\bfoi (?:enviado|despachado)\b|^enviado\b|\bpedido enviado\b",
        ),
        (
            ParcelStatus.PEDIDO,
            r"\bpedido (?:foi )?(?:confirmado|recebido|realizado)\b"
            r"|\brecebemos (?:o )?(?:seu )?pedido\b|\b(?:compra|pagamento) aprovad[oa]\b",
        ),
    )
)
_NUMBER = r"\s*(?:n(?:úmero|º|°|o\.)\s*)?[:#]?\s*#?\s*"
_AMAZON_ORDER = re.compile(r"(?<![\d-])(\d{3}-\d{7}-\d{7})(?![\d-])")
_MERCADOLIVRE_ORDER = re.compile(rf"\b(?:pedido|compra){_NUMBER}(\d{{10,20}})(?![\d-])", re.I)
_MAGALU_ORDER = re.compile(rf"\bpedido{_NUMBER}((?:LU-)?\d{{10,20}})(?![\d-])", re.I)
_CODE = re.compile(r"c[óo]digo de rastre(?:io|amento)\s*(?:é\s*)?:?\s*([A-Z0-9]{8,40})\b", re.I)
_PRODUCT = re.compile(r"^[ \t]*(?:produto|item)\s*:\s*(.+?)[ \t]*$", re.I | re.M)
_QUOTED = re.compile(r"[\"“]([^\"“”]{3,})[\"”]")
_DATE = re.compile(
    r"(?:previsão de entrega|entrega prevista|previst[oa]|chega(?:rá)?(?: até)?|receba até)"
    r"\s*:?\s*(?:para\s+|até\s+|em\s+)?(?:o dia\s+|dia\s+)?(\d{1,2})"
    rf"(?:/(\d{{1,2}})(?:/(\d{{4}}))?|\s+de\s+({'|'.join(MONTHS)}))(?![\d/])"
    r"(?!\s*(?:-|\u2013|a|e|até|ou)\s*\d)",  # a range is not a date
    re.I,
)


def _only(found: list[str]) -> str:
    """The one distinct value, else "": two of them is a guess."""
    values = {v.strip() for v in found}
    return values.pop() if len(values) == 1 else ""


def _words(subject: str) -> str:
    return " ".join(_QUOTED.sub(" ", subject).split()).lower()  # quoted: a product's name


def _says_nothing(subject: str) -> bool:
    """No status word and no veto, so the text may be asked; a veto ends it."""
    text = _words(subject)
    patterns = (_NO_NEWS, _PENDING, _PROBLEM, _NOT_YET, *(p for _, p in _STATUSES))
    return not any(pattern.search(text) for pattern in patterns)


def _status(subject: str) -> ParcelStatus | None:
    text = _words(subject)
    if _NO_NEWS.search(text) or _PENDING.search(text):
        return None
    if _PROBLEM.search(text):
        return ParcelStatus.PROBLEMA
    if _NOT_YET.search(text):
        return None
    found = [status for status, pattern in _STATUSES if pattern.search(text)]
    return found[0] if len(found) == 1 else None


def _read(subject: str, text: str, pattern: re.Pattern[str]) -> tuple[str, ParcelStatus] | None:
    order = _only([m.upper() for m in pattern.findall(f"{subject}\n{text}")])
    status = _status(subject)
    return (order, status) if order and status else None


def _amazon(subject: str, text: str) -> tuple[str, ParcelStatus] | None:
    # shortcut: written without a real message, replace the patterns once the owner provides samples
    return _read(subject, text, _AMAZON_ORDER)


def _mercadolivre(subject: str, text: str) -> tuple[str, ParcelStatus] | None:
    # shortcut: written without a real message, replace the patterns once the owner provides samples
    return _read(subject, text, _MERCADOLIVRE_ORDER)


def _magalu(subject: str, text: str) -> tuple[str, ParcelStatus] | None:
    # shortcut: written without a real message, replace the patterns once the owner provides samples
    return _read(subject, text, _MAGALU_ORDER)


_STORES: dict[str, Callable[[str, str], tuple[str, ParcelStatus] | None]] = {
    "amazon": _amazon,
    "mercadolivre": _mercadolivre,
    "magalu": _magalu,
}


_ORDERS = {"amazon": _AMAZON_ORDER, "mercadolivre": _MERCADOLIVRE_ORDER, "magalu": _MAGALU_ORDER}
# the end of a sentence keeps its mark: "foi entregue?" is a question
_SENTENCE_END = re.compile(r"(?<=[.!?])\s|\n")


def _code(text: str) -> str:
    value = _only([m.upper() for m in _CODE.findall(text)])
    parsed = parse_value(value)
    return parsed[1] if parsed and parsed[0] == "code" else ""


def _eta(text: str, sent: date) -> date | None:
    """Only a full day and month; without a year, the one closest to the message."""
    found: set[date] = set()
    for day, month, year, name in _DATE.findall(text):
        number = int(month) if month else MONTHS.index(name.lower()) + 1
        days: list[date] = []
        for y in [int(year)] if year else [sent.year - 1, sent.year, sent.year + 1]:
            try:
                days.append(date(y, number, int(day)))
            except ValueError:
                continue
        if days:
            found.add(min(days, key=lambda d: abs(d - sent)))
    return found.pop() if len(found) == 1 else None


def parse_store_email(
    store: str, subject: str, text: str, *, at: datetime, source: str
) -> Sighting | None:
    """None unless there is exactly one order number and a status word known for it."""
    reader = _STORES.get(store)
    read = reader(subject, text) if reader else None
    if read is None:
        return None
    order, status = read
    whole = f"{subject}\n{text}"
    product = _only(_PRODUCT.findall(text)) or _only(_QUOTED.findall(subject))
    return Sighting(
        source,
        status,
        at,
        store=store,
        order=order,
        code=_code(whole),
        # cut here: the source keeps it for a day, and a long line may run into an address
        product=clean(product, MAX_PRODUCT),
        eta=_eta(whole, at.date()),
    )


def parse_store_notice(
    store: str, title: str, text: str, *, at: datetime, source: str
) -> Sighting | None:
    """A store's phone notice. `order` is "" when it names none: the caller picks the parcel."""
    pattern = _ORDERS.get(store)
    whole = f"{title}\n{text}"
    orders = {m.upper() for m in pattern.findall(whole)} if pattern else set[str]()
    if pattern is None or len(orders) > 1:
        return None
    said = title
    if _says_nothing(title):
        said = _SENTENCE_END.split(_QUOTED.sub(" ", text).strip(), maxsplit=1)[0]
    status = _status(said)
    if status is None:
        return None
    return Sighting(
        source,
        status,
        at,
        store=store,
        order=next(iter(orders), ""),
        code=_code(whole),
        product=clean(_only(_PRODUCT.findall(text)) or _only(_QUOTED.findall(title)), MAX_PRODUCT),
        eta=_eta(whole, at.date()),
    )
