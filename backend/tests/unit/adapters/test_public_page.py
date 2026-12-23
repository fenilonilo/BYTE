from __future__ import annotations

import asyncio
import gzip
import socket
from typing import TYPE_CHECKING, Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.adapters.web import public_page
from app.adapters.web.public_page import fetch_public_text, is_public
from app.domain.exceptions import ParcelLoginError, ParcelSourceError, UnsafeUrlError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = pytest.mark.unit

PUBLIC = "93.184.216.34"
OTHER = "93.184.216.35"
URL = "https://rastreio.example/p/1"
WORDS = "Seu pedido saiu para entrega e chega hoje. " * 8
PAGE = f"<html><head><style>.a{{}}</style></head><body><p>{WORDS}</p></body></html>"


class Dns:
    """Answers per name, one list a lookup; the last one repeats."""

    def __init__(self) -> None:
        self.answers: dict[str, list[list[str]]] = {"rastreio.example": [[PUBLIC]]}
        self.asked: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.asked.append(host)
        queue = self.answers[host]
        return queue.pop(0) if len(queue) > 1 else queue[0]


class Web:
    def __init__(self) -> None:
        self.dns = Dns()
        self.dialed: list[str] = []
        self.requests: list[web.Request] = []
        self.pages: dict[str, Any] = {}

    def page(self, path: str, body: str | bytes = PAGE, status: int = 200, **headers: str) -> None:
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        headers.setdefault("Content-Type", "text/html; charset=utf-8")
        data = body.encode() if isinstance(body, str) else body
        self.pages[path] = lambda: web.Response(status=status, body=data, headers=headers)

    def redirect(self, path: str, location: str, status: int = 302) -> None:
        self.pages[path] = lambda: web.Response(status=status, headers={"Location": location})

    async def handle(self, request: web.Request) -> web.StreamResponse:
        self.requests.append(request)
        made = self.pages[request.path]()
        return await made if asyncio.iscoroutine(made) else made

    async def get(self, url: str = URL) -> str:
        return await fetch_public_text(url, resolve=self.dns)


def _no_tls(*_: object) -> None:
    return None


@pytest.fixture
async def site(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Web]:
    """The real connector; only the socket goes to loopback instead of the address it chose."""
    fake = Web()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    server = TestServer(app)
    await server.start_server()

    async def start_connection(addr_infos: Any, **_: Any) -> socket.socket:
        fake.dialed += [info[4][0] for info in addr_infos]
        sock = socket.socket()
        sock.setblocking(False)
        assert server.port is not None
        await asyncio.get_running_loop().sock_connect(sock, ("127.0.0.1", server.port))
        return sock

    monkeypatch.setattr("aiohappyeyeballs.start_connection", start_connection)
    monkeypatch.setattr(aiohttp.TCPConnector, "_get_ssl_context", _no_tls)
    fake.page("/p/1")
    try:
        yield fake
    finally:
        await server.close()


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.9", "172.31.255.1", "192.168.0.1", "169.254.169.254",
        "100.64.0.1", "100.127.255.254", "0.0.0.0", "224.0.0.1", "240.0.0.1", "255.255.255.255",
        "::1", "::", "fc00::1", "fd7a:115c:a1e0::1", "fe80::1", "fec0::1", "ff02::1",
        "::ffff:127.0.0.1", "::ffff:192.168.0.1", "::10.0.0.1", "64:ff9b::a00:1",
        "64:ff9b:1::808:808", "2002:a00:1::1", "2001:db8::1", "2606:4700::1%eth0", "not an ip",
    ],
)  # fmt: skip
def test_what_is_not_public(address: str) -> None:
    assert not is_public(address)


@pytest.mark.parametrize(
    "address", [PUBLIC, "8.8.8.8", "2606:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"]
)
def test_what_is_public(address: str) -> None:
    assert is_public(address)


async def test_reads_the_text_of_a_public_page(site: Web) -> None:
    text = await site.get()
    assert "saiu para entrega" in text
    assert "<p>" not in text
    assert ".a{}" not in text
    assert site.dialed == [PUBLIC]


async def test_says_nothing_about_who_asks(site: Web) -> None:
    site.redirect("/a", "/p/1")
    site.pages["/a"] = lambda: web.Response(
        status=302, headers={"Location": "/p/1", "Set-Cookie": "session=1"}
    )
    await site.get("https://rastreio.example/a")
    for request in site.requests:
        assert request.headers["User-Agent"] == "Mozilla/5.0 (compatible)"
        for name in ("Cookie", "Referer", "Authorization"):
            assert name not in request.headers


async def test_the_environment_proxy_is_not_used(
    site: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    await site.get()
    assert site.dialed == [PUBLIC]


@pytest.mark.parametrize(
    "url",
    [
        "http://rastreio.example/p/1",
        "ftp://rastreio.example/",
        "file:///etc/passwd",
        "https://rastreio.example:8080/p/1",
        "https://rastreio.example:80/",
        "https://user:pw@rastreio.example/",
        "https://user@rastreio.example/",
        "https://127.0.0.1/",
        "https://10.0.0.1/",
        "https://8.8.8.8/",  # no literal at all, public ones neither
        "https://2130706433/",
        "https://017700000001/",
        "https://0177.0.0.1/",
        "https://0x7f000001/",
        "https://0x7f.0.0.1/",
        "https://127.0.0.0x1/",
        "https://127.1/",
        "https://127.0.0.1./",
        "https://[::1]/",
        "https://[fe80::1%25eth0]/",
        "https://[::ffff:127.0.0.1]/",
        "https://[::ffff:7f00:1]/",
        "https://[fc00::1]/",
        "https://①②⑦.0.0.1/",
        "https://\uff11\uff12\uff17.0.0.1/",  # fullwidth digits
        "https://localhost/",
        "https://LOCALHOST/",
        "https://localhost./",
        "https://rastreio.example./p/1",
        "https://db/",
        "https://rastreio.example\\@127.0.0.1/",
        "https://rastreio.exa\tmple/",
        "https://rastreio example/",
        "https://[rastreio.example/",
        "https://rastreio.example:99999/",
        "https:///p/1",
        "rastreio.example/p/1",
        "",
    ],
)
async def test_refuses_the_address_itself(site: Web, url: str) -> None:
    with pytest.raises(UnsafeUrlError):
        await site.get(url)
    assert site.dialed == []
    assert site.dns.asked == []


@pytest.mark.parametrize(
    "answer",
    [
        ["127.0.0.1"], ["10.0.0.7"], ["172.16.0.1"], ["192.168.1.1"], ["169.254.1.1"],
        ["100.100.100.100"], ["::1"], ["fc00::2"], ["::ffff:127.0.0.1"],
        [PUBLIC, "192.168.0.10"], ["192.168.0.10", PUBLIC], [PUBLIC, "fd00::1"],
    ],
)  # fmt: skip
async def test_refuses_a_name_with_any_private_address(site: Web, answer: list[str]) -> None:
    site.dns.answers["rastreio.example"] = [answer]
    with pytest.raises(UnsafeUrlError) as caught:
        await site.get()
    assert site.dialed == []
    assert not any(a in str(caught.value) for a in answer)


async def test_dials_the_address_it_checked_after_one_lookup(site: Web) -> None:
    site.dns.answers["rastreio.example"] = [[PUBLIC], ["127.0.0.1"]]
    await site.get()
    assert site.dns.asked == ["rastreio.example"]
    assert site.dialed == [PUBLIC]


async def test_the_next_hop_is_looked_up_and_checked_again(site: Web) -> None:
    site.dns.answers["rastreio.example"] = [[PUBLIC], ["127.0.0.1"]]
    site.redirect("/a", "/p/1")
    with pytest.raises(UnsafeUrlError):
        await site.get("https://rastreio.example/a")
    assert site.dialed == [PUBLIC]


async def test_dials_only_the_ipv4_addresses(site: Web) -> None:
    """A LAN device may hold a global IPv6 address, which no check tells from the internet."""
    site.dns.answers["rastreio.example"] = [["2606:4700::1111", PUBLIC, OTHER]]
    await site.get()
    assert sorted(site.dialed) == [PUBLIC, OTHER]


async def test_a_name_with_only_ipv6_is_not_read(site: Web) -> None:
    site.dns.answers["rastreio.example"] = [["2606:4700::1111"]]
    with pytest.raises(ParcelSourceError):
        await site.get()
    assert site.dialed == []


async def test_an_unknown_name_is_not_read(site: Web) -> None:
    async def resolve(host: str) -> list[str]:
        raise socket.gaierror("no such name")

    with pytest.raises(ParcelSourceError):
        await fetch_public_text(URL, resolve=resolve)
    assert site.dialed == []


async def test_punycode_and_upper_case_names_are_checked_like_any_other(site: Web) -> None:
    site.dns.answers["xn--caf-dma.example"] = [["127.0.0.1"]]
    site.dns.answers["rastreio.example"] = [["127.0.0.1"]]
    for url in ("https://café.example/", "https://RASTREIO.Example/"):
        with pytest.raises(UnsafeUrlError):
            await site.get(url)
    assert site.dns.asked == ["xn--caf-dma.example", "rastreio.example"]
    assert site.dialed == []


@pytest.mark.parametrize(
    "location",
    [
        "http://rastreio.example/p/1",
        "http://10.0.0.1/login",
        "https://rastreio.example:8443/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://2130706433/",
        "//192.168.0.1/",
        "//localhost/",
        "https://privado.example/",
        "https://user:pw@rastreio.example/",
        "file:///etc/passwd",
        "https://[oops/",
    ],
)
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_every_redirect_is_checked(site: Web, location: str, status: int) -> None:
    site.dns.answers["privado.example"] = [["192.168.0.2"]]
    site.redirect("/a", location, status)
    with pytest.raises(UnsafeUrlError):
        await site.get("https://rastreio.example/a")
    assert site.dialed == [PUBLIC]


@pytest.mark.parametrize("location", ["/p/1", "p/1", "//rastreio.example/p/1", "?x=1"])
async def test_a_location_without_scheme_or_host_stays_on_the_checked_host(
    site: Web, location: str
) -> None:
    target = site.pages["/p/1"]
    moved = web.Response(status=302, headers={"Location": location})
    hops = iter([moved])
    path = "/p/1" if location == "?x=1" else "/a"
    site.pages[path] = lambda: next(hops, None) or target()
    await site.get(f"https://rastreio.example{path}")
    assert site.dialed == [PUBLIC, PUBLIC]


async def test_follows_three_redirects_and_no_more(site: Web) -> None:
    for i in range(3):
        site.redirect(f"/r{i}", f"/r{i + 1}")
    site.page("/r3")
    assert "entrega" in await site.get("https://rastreio.example/r0")
    site.redirect("/r3", "/p/1")
    with pytest.raises(ParcelSourceError):
        await site.get("https://rastreio.example/r0")
    assert len(site.dialed) == 8


async def test_a_redirect_without_location(site: Web) -> None:
    site.page("/a", status=302)
    with pytest.raises(ParcelSourceError):
        await site.get("https://rastreio.example/a")


@pytest.mark.parametrize("path", ["/login", "/ap/signin", "/conta/Entrar", "/sign-in.aspx"])
async def test_a_redirect_to_a_sign_in_page(site: Web, path: str) -> None:
    site.redirect("/a", f"{path}?next=/p/1")
    with pytest.raises(ParcelLoginError):
        await site.get("https://rastreio.example/a")
    assert len(site.requests) == 1


async def test_a_password_field_is_a_login_page(site: Web) -> None:
    site.page("/p/1", f"{PAGE}<form><input name=s TYPE='Password'></form>")
    with pytest.raises(ParcelLoginError):
        await site.get()


@pytest.mark.parametrize("status", [401, 403, 404, 500, 204])
async def test_an_error_status(site: Web, status: int) -> None:
    site.page("/p/1", status=status)
    with pytest.raises(ParcelSourceError) as caught:
        await site.get()
    assert isinstance(caught.value, ParcelLoginError) == (status == 401)


@pytest.mark.parametrize("kind", ["image/png", "application/pdf", "application/octet-stream"])
async def test_only_text_types(site: Web, kind: str) -> None:
    site.page("/p/1", Content_Type=kind)
    with pytest.raises(ParcelSourceError):
        await site.get()


@pytest.mark.parametrize("kind", ["text/plain", "application/json"])
async def test_plain_text_and_json_come_as_they_are(site: Web, kind: str) -> None:
    site.page("/p/1", '{"status": "<entregue>", "x": "' + "a" * 300 + '"}', Content_Type=kind)
    assert '"<entregue>"' in await site.get()


async def test_a_body_over_one_megabyte(site: Web) -> None:
    site.page("/p/1", "a " * 1_000_000)
    with pytest.raises(ParcelSourceError):
        await site.get()


async def test_a_compressed_body_counts_after_decompression(site: Web) -> None:
    bomb = gzip.compress(b"a " * 3_000_000)
    assert len(bomb) < public_page.MAX_BYTES
    site.page("/p/1", bomb, Content_Encoding="gzip")
    with pytest.raises(ParcelSourceError):
        await site.get()


async def test_a_slow_body(site: Web, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(public_page, "TIMEOUT", 0.3)

    async def slow() -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "text/html"})
        await response.prepare(site.requests[-1])
        await response.write(b"<p>a")
        await asyncio.sleep(2)
        return response

    site.pages["/p/1"] = slow
    async with asyncio.timeout(1.5):
        with pytest.raises(ParcelSourceError):
            await site.get()


@pytest.mark.parametrize("charset", ["nope", "rot13", "punycode", "zip"])
async def test_a_bogus_charset_is_read_as_utf8(site: Web, charset: str) -> None:
    site.page("/p/1", Content_Type=f"text/html; charset={charset}")
    assert "entrega" in await site.get()


async def test_a_page_built_by_scripts_has_no_text(site: Web) -> None:
    site.page("/p/1", f"<div id=app></div><script>var a = '{WORDS}';</script>")
    with pytest.raises(ParcelSourceError):
        await site.get()


async def test_a_long_page_keeps_the_part_that_matters(site: Web) -> None:
    filler = "lorem ipsum dolor " * 1000
    site.page("/p/1", f"<p>{filler}</p><p>Objeto entregue ao destinatario</p><p>{filler}</p>")
    text = await site.get()
    assert len(text) <= 4000
    assert "Objeto entregue" in text


async def test_the_connection_is_tls_with_the_name_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    async def create(self: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append((kwargs["ssl"], kwargs["server_hostname"], kwargs["addr_infos"][0][4]))
        raise TimeoutError

    monkeypatch.setattr(aiohttp.TCPConnector, "_wrap_create_connection", create)
    with pytest.raises(ParcelSourceError):
        await fetch_public_text(URL, resolve=Dns())
    ssl, name, target = seen[0]
    assert ssl.check_hostname
    assert name == "rastreio.example"
    assert target == (PUBLIC, 443)
