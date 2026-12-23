"""Every message here is INVENTED: no real mailbox and no real store e-mail was used."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from pydantic import SecretStr

from app.adapters.google import gmail_orders as module
from app.adapters.google.gmail_orders import GmailOrders
from app.adapters.google.mail_sender import sender_store
from app.adapters.memory.in_memory_state import InMemoryState
from app.application.parcels import SOURCE_TIMEOUT
from app.domain.exceptions import ParcelSourceError
from app.domain.parcels import Parcel, ParcelStatus as S
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
ORDER = "701-1234567-7654321"
SECRET_WORDS = "Rua das Flores Inventadas 42"
GOOD_AUTH = "mx.google.com;\r\n dkim=pass header.i=@amazon.com.br header.s=k1;\r\n spf=pass"
GOOD_FROM = "Amazon.com.br <pedidos@amazon.com.br>"


def headers(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"name": n, "value": v} for n, v in pairs]


def mail(sender: str = GOOD_FROM, *auth: str) -> list[dict[str, str]]:
    return headers(*(("Authentication-Results", a) for a in auth or (GOOD_AUTH,)), ("From", sender))


def dkim(domain: str, result: str = "pass") -> str:
    return f"mx.google.com; dkim={result} header.i=@{domain}; spf=pass"


# ── who sent it ──


@pytest.mark.parametrize(
    ("sender", "auth", "store"),
    [
        (GOOD_FROM, GOOD_AUTH, "amazon"),
        ("PEDIDOS@AMAZON.COM.BR", "MX.GOOGLE.COM; DKIM=PASS header.d=Amazon.com.br", "amazon"),
        ('"Loja, a sua" <a@marketing.magalu.com>', dkim("magalu.com"), "magalu"),
        ("a@mercadolibre.com", dkim("envio.mercadolibre.com"), "mercadolivre"),
        ("a@magazineluiza.com.br (Magalu)", dkim("magazineluiza.com.br"), "magalu"),
        (
            "=?utf-8?q?Mercado?=\r\n <a@mercadolivre.com.br>",
            dkim("mercadolivre.com.br"),
            "mercadolivre",
        ),
    ],
)
def test_a_store_that_signed_its_mail_counts(sender: str, auth: str, store: str) -> None:
    assert sender_store(mail(sender, auth)) == store


@pytest.mark.parametrize(
    "found",
    [
        # a display name that looks like an address
        mail('"pedidos@amazon.com.br" <x@evil.com>', dkim("evil.com")),
        mail("pedidos@amazon.com.br <x@evil.com>", GOOD_AUTH),
        mail("<pedidos@amazon.com.br> <x@evil.com>", GOOD_AUTH),
        # several addresses
        mail("pedidos@amazon.com.br, x@evil.com", GOOD_AUTH),
        mail("x@evil.com <pedidos@amazon.com.br>", GOOD_AUTH),
        # two From headers
        headers(("Authentication-Results", GOOD_AUTH), ("From", GOOD_FROM), ("from", "x@evil.com")),
        headers(("Authentication-Results", GOOD_AUTH)),
        # a store name inside another domain
        mail("a@amazon.com.br.example.com", dkim("amazon.com.br.example.com")),
        mail("a@minhamagalu.com", dkim("minhamagalu.com")),
        mail("a@amazon.com.br.example.com", GOOD_AUTH),
        mail("a@amazon.com", dkim("amazon.com")),
        # comments and folding
        mail("x@evil.com (pedidos@amazon.com.br)", GOOD_AUTH),
        mail("Amazon\r\n <x@evil.com>\r\n (<pedidos@amazon.com.br>)", GOOD_AUTH),
        mail("<pedidos@amazon.com.br", GOOD_AUTH),
        mail("pedidos@amazon.com.br (", GOOD_AUTH),
        # no DKIM, or not Google's word for it
        mail(GOOD_FROM, "mx.google.com; spf=pass smtp.mailfrom=amazon.com.br"),
        mail(GOOD_FROM, dkim("amazon.com.br", "fail")),
        mail(GOOD_FROM, "evil.com; dkim=pass header.i=@amazon.com.br"),
        headers(("From", GOOD_FROM)),
        # a header the sender wrote, above and below Google's
        mail(GOOD_FROM, "evil.com; dkim=pass header.i=@amazon.com.br", dkim("evil.com")),
        mail(GOOD_FROM, dkim("evil.com"), GOOD_AUTH),
        # pass for another domain next to fail for the store
        mail(
            GOOD_FROM,
            "mx.google.com; dkim=pass header.i=@evil.com; dkim=fail header.i=@amazon.com.br",
        ),
        # the sender's own text inside Google's header
        mail(
            GOOD_FROM,
            'mx.google.com; spf=pass smtp.mailfrom="a; dkim=pass header.i=@amazon.com.br"@evil.com',
        ),
        mail(
            GOOD_FROM,
            'mx.google.com; spf=pass (google.com: domain of "a); dkim=pass '
            'header.i=@amazon.com.br ("@evil.com designates 1.2.3.4) smtp.mailfrom=b@evil.com',
        ),
        mail(GOOD_FROM, "mx.google.com; spf=pass (a (b); dkim=pass header.i=@amazon.com.br)"),
    ],
)
def test_anything_doubtful_is_refused(found: list[dict[str, str]]) -> None:
    assert sender_store(found) is None


# ── the source ──


def encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def message(
    subject: str = "Seu pedido foi enviado",
    text: str = f"Pedido {ORDER}. {SECRET_WORDS}.",
    at: datetime = NOW - DAY,
    sender: str = GOOD_FROM,
    html: str = "",
) -> dict[str, Any]:
    parts = [{"mimeType": "text/html", "body": {"data": encode(html)}}]
    if not html:
        parts = [{"mimeType": "text/plain", "body": {"data": encode(text)}}]
    return {
        "internalDate": str(int(at.timestamp() * 1000)),
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [*mail(sender), {"name": "Subject", "value": subject}],
            "parts": parts,
        },
    }


class Google:
    def __init__(self) -> None:
        self.mail: dict[str, dict[str, Any]] = {}  # oldest first
        self.token: tuple[int, dict[str, object]] = (
            200,
            {"access_token": "at-token", "expires_in": 3600},
        )
        self.broken: dict[str, int] = {}
        self.listing = 200
        self.delay = 0.0
        self.seen: list[tuple[str, str]] = []  # (id, format)
        self.queries: list[dict[str, str]] = []

    async def give_token(self, request: web.Request) -> web.Response:
        return web.json_response(self.token[1], status=self.token[0])

    async def list_(self, request: web.Request) -> web.Response:
        self.queries.append(dict(request.query))
        ids = [{"id": i} for i in reversed(self.mail)]
        return web.json_response({"messages": ids}, status=self.listing)

    async def get(self, request: web.Request) -> web.Response:
        mid, form = request.match_info["mid"], request.query["format"]
        self.seen.append((mid, form))
        await asyncio.sleep(self.delay)
        if mid in self.broken:
            return web.json_response({}, status=self.broken[mid])
        found = self.mail[mid]
        if form == "metadata":
            wanted = {"From", "Subject", "Authentication-Results", "Date"}
            assert set(request.query.getall("metadataHeaders")) == wanted
            payload = {"headers": found["payload"]["headers"]}
            found = {"internalDate": found["internalDate"], "payload": payload}
        return web.Response(text=json.dumps(found), content_type="application/json")


class Kit:
    def __init__(self, google: Google) -> None:
        self.google = google
        self.state = InMemoryState()
        self.log = RecordingLogger()
        self.made: list[GmailOrders] = []
        self.source = self.new()

    def new(self) -> GmailOrders:
        """A restart: same state."""
        source = GmailOrders("cid", SecretStr("cs"), SecretStr("rt"), self.state, self.log)
        self.made.append(source)
        return source

    async def fetch(self, *parcels: Parcel, now: datetime = NOW) -> list[Any]:
        return list(await self.source.fetch(parcels, now))


@pytest.fixture
async def kit(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Kit]:
    google = Google()
    app = web.Application()
    app.router.add_post("/token", google.give_token)
    app.router.add_get("/messages", google.list_)
    app.router.add_get("/messages/{mid}", google.get)
    async with TestServer(app, host="127.0.0.1") as server:
        monkeypatch.setattr(module, "API", str(server.make_url("/messages")))
        monkeypatch.setattr(module, "TOKEN_URL", str(server.make_url("/token")))
        made = Kit(google)
        yield made
        for source in made.made:
            await source.aclose()


async def test_old_mail_is_silent_and_new_mail_is_not(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    (first,) = await kit.fetch()
    assert (first.source, first.store, first.order, first.status, first.silent) == (
        "gmail",
        "amazon",
        ORDER,
        S.ENVIADO,
        True,
    )
    assert first.at == NOW - DAY
    query = kit.google.queries[0]
    assert query["maxResults"] == "500"
    assert query["q"].startswith("newer_than:30d from:(amazon.com.br OR ")
    kit.google.mail["b"] = message("Seu pedido foi entregue", at=NOW + HOUR)
    found = await kit.fetch(now=NOW + 2 * HOUR)
    assert [(s.status, s.silent) for s in found if s.status is S.ENTREGUE] == [(S.ENTREGUE, False)]
    assert [form for mid, form in kit.google.seen if mid == "a"] == ["metadata", "full"]


async def test_the_first_reading_lasts_over_several_runs(kit: Kit) -> None:
    for n in range(30):
        kit.google.mail[f"m{n:02}"] = message(at=NOW - 2 * DAY + n * HOUR)
    await kit.fetch()
    read = [mid for mid, form in kit.google.seen if form == "full"]
    assert read == [f"m{n:02}" for n in range(25)]  # oldest first
    kit.google.seen.clear()
    kit.source = kit.new()
    found = await kit.fetch(now=NOW + HOUR)
    opened = [mid for mid, form in kit.google.seen if form == "full"]
    assert opened == [f"m{n}" for n in range(25, 30)]
    assert all(s.silent for s in found)


async def test_a_forged_sender_is_never_opened(kit: Kit) -> None:
    kit.google.mail["a"] = message(sender="x@evil.com")
    assert await kit.fetch() == []
    assert kit.google.seen == [("a", "metadata")]
    assert await kit.fetch(now=NOW + HOUR) == []
    assert len(kit.google.seen) == 1  # handled: not asked again
    assert (await kit.source.status(NOW)).unknown == 1


async def test_an_unknown_layout_is_counted_for_30_days(kit: Kit) -> None:
    kit.google.mail["a"] = message("Ofertas para você")
    assert await kit.fetch() == []
    state = await kit.source.status(NOW)
    assert (state.unknown, state.read_at, state.refused) == (1, NOW, "")
    assert (await kit.source.status(NOW + 31 * DAY)).unknown == 0


async def test_html_is_read_when_there_is_no_plain_text(kit: Kit) -> None:
    html = f"<style>x</style><p>Pedido <b>{ORDER}</b></p><p><b>Produto:</b> Fone</p>"
    kit.google.mail["a"] = message(html=html)
    (found,) = await kit.fetch()
    assert (found.order, found.product) == (ORDER, "Fone")


async def test_nothing_of_the_body_is_kept_or_logged(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    kit.google.mail["b"] = message("Assunto Inventado Privado", sender="x@evil.com")
    found = await kit.fetch()
    kept = json.dumps(await kit.state.read("gmail")) + repr(kit.log.events) + repr(found)
    for secret in (SECRET_WORDS, "Privado", "evil.com", "Seu pedido", "at-token"):
        assert secret not in kept


async def test_a_network_error_leaves_the_message_for_the_next_run(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    kit.google.mail["b"] = message()
    kit.google.broken["a"] = 500
    assert len(await kit.fetch()) == 1
    del kit.google.broken["a"]
    kit.google.seen.clear()
    await kit.fetch(now=NOW + HOUR)
    assert {mid for mid, _ in kit.google.seen} == {"a"}


async def test_a_message_gone_or_broken_is_handled(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    kit.google.mail["b"] = {"internalDate": "x", "payload": {"headers": mail()}}
    kit.google.broken["a"] = 404
    assert await kit.fetch() == []
    kit.google.seen.clear()
    await kit.fetch(now=NOW + HOUR)
    assert kit.google.seen == []


async def test_news_nobody_recorded_is_given_again(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    (first,) = await kit.fetch()
    kit.source = kit.new()
    assert await kit.fetch(now=NOW + HOUR) == [first]
    held = Parcel("p", updated=first.at, store="amazon", order=ORDER, sources=frozenset({"gmail"}))
    assert await kit.fetch(held, now=NOW + 2 * HOUR) == []
    assert await kit.fetch(now=NOW + 25 * HOUR) == []  # not for ever


async def test_an_expired_token_stops_only_this_source(kit: Kit) -> None:
    kit.google.token = (400, {"error": "invalid_grant"})
    with pytest.raises(ParcelSourceError):
        await kit.fetch()
    assert (await kit.source.status(NOW)).refused == "token"
    kit.google.token = (200, {"access_token": "at-token", "expires_in": 3600})
    with pytest.raises(ParcelSourceError):
        await kit.fetch()
    assert kit.google.queries == []


@pytest.mark.parametrize(("status", "refused"), [(403, "api"), (500, "")])
async def test_a_listing_that_fails_is_tried_again(kit: Kit, status: int, refused: str) -> None:
    kit.google.listing = status
    with pytest.raises(ParcelSourceError):
        await kit.fetch()
    state = await kit.source.status(NOW)
    assert (state.refused, state.failing) == (refused, True)
    kit.google.listing = 200
    await kit.fetch()
    state = await kit.source.status(NOW)
    assert (state.refused, state.failing) == ("", False)


async def test_a_run_stops_in_time(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    assert module.RUN_SECONDS + 2 * module.TIMEOUT < SOURCE_TIMEOUT
    monkeypatch.setattr(module, "RUN_SECONDS", 0.3)
    kit.google.delay = 0.1
    for n in range(5):
        kit.google.mail[f"m{n}"] = message()
    found = await kit.fetch()
    assert 0 < len(found) < 5


async def test_a_source_is_not_failing_while_it_reads(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    kit.google.delay = 0.1
    running = asyncio.create_task(kit.fetch())
    while not kit.google.seen:  # noqa: ASYNC110 - the fake server has no event
        await asyncio.sleep(0.01)
    assert not (await kit.source.status(NOW)).failing
    await running


async def test_a_reading_cut_off_shows_as_failing(kit: Kit) -> None:
    kit.google.mail["a"] = message()
    kit.google.delay = 1.0
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(kit.fetch(), 0.3)
    assert (await kit.source.status(NOW)).failing
