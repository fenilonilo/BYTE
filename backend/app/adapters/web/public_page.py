"""One public https page as plain text. Every address, redirect and body is hostile."""

from __future__ import annotations

import asyncio
import codecs
import re
import socket
from bisect import bisect_right
from html.parser import HTMLParser
from http import HTTPStatus
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import TYPE_CHECKING

import aiohttp
import yarl
from aiohttp.abc import AbstractResolver, ResolveResult

from app.domain.exceptions import ParcelLoginError, ParcelSourceError, UnsafeUrlError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    Resolve = Callable[[str], Awaitable[Sequence[str]]]

_PORT = 443
TIMEOUT = 10.0  # names, every hop and the body together
MAX_BYTES = 1_000_000  # after decompression
MAX_REDIRECTS = 3
MAX_TEXT = 4000
MIN_TEXT = 200  # less than this is a page that builds itself with scripts
TYPES = ("text/html", "text/plain", "application/json")
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible)", "Accept-Encoding": "gzip, deflate"}
_REDIRECTS = (301, 302, 303, 307, 308)
_CGNAT = ip_network("100.64.0.0/10")  # the tailnet
_NAT64 = ip_network("64:ff9b::/96")
_UNICAST_V6 = ip_network("2000::/3")
# a name with a dot whose last label has a letter: no IP literal in any spelling, no bare host
_NAME = re.compile(r"(?:[a-z0-9_-]+\.)+(?!0x)(?=[0-9-]*[a-z])[a-z0-9-]+")
_SIGN_IN = re.compile(r"/(log-?in|sign[-_]?in|entrar|auth|sso)(?![a-z])", re.IGNORECASE)
_CHARSETS = frozenset({"utf-8", "ascii", "iso8859-1", "iso8859-15", "cp1252"})
_KEYWORDS = re.compile(
    r"entreg|rastre|tr[aâ]nsito|enviad|postad|previs|pedido|encomenda|saiu|status|deliver|shipp",
    re.IGNORECASE,
)


def is_public(address: str) -> bool:
    try:
        ip = ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, IPv6Address):
        wrapped = ip.ipv4_mapped or ip.sixtofour
        if ip in _NAT64:
            wrapped = IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip.scope_id is not None:
            return False
        if wrapped is None:
            # `is_global` alone lets site-local and ::a.b.c.d through
            return ip in _UNICAST_V6 and ip.is_global
        ip = wrapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip in _CGNAT)


async def system_resolve(host: str) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, _PORT, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in found]


def _checked(address: str, base: yarl.URL | None = None) -> yarl.URL:
    """The one check of every address asked for, the first and each redirect."""
    refused = UnsafeUrlError("link refused")
    if not address.isprintable() or " " in address or "\\" in address:
        raise refused
    try:
        url = yarl.URL(address)
        if base is not None:
            url = base.join(url)
        host, port = url.raw_host, url.port
    except ValueError:
        raise refused from None
    anonymous = url.user is None and url.password is None
    if url.scheme != "https" or port != _PORT or not anonymous or not _NAME.fullmatch(host or ""):
        raise refused
    return url


class _Pinned(AbstractResolver):
    """Looks a name up once and hands the connector exactly the addresses that passed."""

    def __init__(self, resolve: Resolve, check: Callable[[str], bool]) -> None:
        self._resolve = resolve
        self._check = check

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        found = await self._resolve(host)
        if not all(map(self._check, found)):
            raise UnsafeUrlError("link refused")
        # IPv4 only: a LAN device with a global IPv6 address looks like the internet
        usable = [a for a in dict.fromkeys(found) if ":" not in a]
        if not usable:
            raise ParcelSourceError("page has no IPv4 address")
        flags = socket.AI_NUMERICHOST | socket.AI_NUMERICSERV
        return [
            ResolveResult(
                hostname=host, host=a, port=port, family=socket.AF_INET, proto=0, flags=flags
            )
            for a in usable
        ]

    async def close(self) -> None:
        pass


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.words: list[str] = []
        self.password = False
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "template"):
            self._hidden += 1
        elif tag == "input" and (dict(attrs).get("type") or "").lower() == "password":
            self.password = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "template"):
            self._hidden = max(0, self._hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.words.append(data)


def _excerpt(text: str) -> str:
    """At most MAX_TEXT characters, from where the delivery words are thickest."""
    at = [m.start() for m in _KEYWORDS.finditer(text)]
    if len(text) <= MAX_TEXT or not at:
        return text[:MAX_TEXT]
    lead = 500
    best = max(range(len(at)), key=lambda i: bisect_right(at, at[i] + MAX_TEXT - lead) - i)
    start = max(0, at[best] - lead)
    return text[start : start + MAX_TEXT]


def _parsed(body: str) -> _Text:
    parser = _Text()
    parser.feed(body)
    parser.close()
    return parser


def html_text(body: str) -> str:
    """The visible text of an HTML document, one piece of markup per line."""
    return "\n".join(_parsed(body).words)


def _readable(body: str, *, html: bool) -> str:
    if html:
        parser = _parsed(body)
        if parser.password:
            raise ParcelLoginError("page asks to sign in")
        body = " ".join(parser.words)
    text = " ".join(body.split())
    if len(text) < MIN_TEXT:
        raise ParcelSourceError("page has almost no text")
    return _excerpt(text)


def _charset(name: str | None) -> str:
    # a page picks its own charset: some codecs are quadratic or not text at all
    try:
        known = codecs.lookup(name or "utf-8").name
    except (LookupError, ValueError):
        return "utf-8"
    return known if known in _CHARSETS else "utf-8"


async def _page(res: aiohttp.ClientResponse) -> str:
    if res.status == HTTPStatus.UNAUTHORIZED:  # 403 is often a bot wall, not a login
        raise ParcelLoginError("page asks to sign in")
    if res.status != HTTPStatus.OK or res.content_type not in TYPES:
        raise ParcelSourceError(f"page answered {res.status} or not text")
    body = bytearray()
    async for chunk in res.content.iter_chunked(16_384):
        body += chunk
        if len(body) > MAX_BYTES:
            raise ParcelSourceError("page too large")
    text = body.decode(_charset(res.charset), errors="replace")
    # a thread: a megabyte of broken markup must not stall everything else
    return await asyncio.to_thread(_readable, text, html=res.content_type == "text/html")


async def _follow(address: str, resolve: Resolve, check: Callable[[str], bool]) -> str:
    url = _checked(address)
    connector = aiohttp.TCPConnector(
        resolver=_Pinned(resolve, check),
        use_dns_cache=False,
        force_close=True,
        family=socket.AF_INET,
    )
    async with aiohttp.ClientSession(
        connector=connector,
        cookie_jar=aiohttp.DummyCookieJar(),
        headers=_HEADERS,
        trust_env=False,  # no proxy, no netrc
    ) as session:
        for _ in range(MAX_REDIRECTS + 1):
            async with session.get(url, allow_redirects=False) as res:
                if res.status not in _REDIRECTS:
                    return await _page(res)
                location = res.headers.get("Location")
            if location is None:
                raise ParcelSourceError("redirect without a target")
            url = _checked(location, url)
            if _SIGN_IN.search(url.path):
                raise ParcelLoginError("page asks to sign in")
    raise ParcelSourceError("too many redirects")


async def fetch_public_text(
    url: str, *, resolve: Resolve = system_resolve, connect_check: Callable[[str], bool] = is_public
) -> str:
    """The text of a public https page, ready for the model.

    Must not be opened -> UnsafeUrlError. Cannot be read -> ParcelSourceError.
    """
    try:
        async with asyncio.timeout(TIMEOUT):
            return await _follow(url, resolve, connect_check)
    except (UnsafeUrlError, ParcelSourceError):
        raise
    except Exception as exc:  # whatever a hostile server manages to raise
        raise ParcelSourceError("page could not be read") from exc
