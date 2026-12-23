"""Which store really sent a message, or none. Every header is hostile."""

from __future__ import annotations

import re

STORES = {
    "amazon": ("amazon.com.br",),
    "mercadolivre": ("mercadolivre.com.br", "mercadolibre.com"),
    "magalu": ("magazineluiza.com.br", "magalu.com"),
}
_JUDGE = "mx.google.com"
_ADDRESS = re.compile(r"[a-z0-9._%+-]+@((?:[a-z0-9-]+\.)+[a-z]{2,})")


def _bare(value: str) -> str | None:
    """Without comments and quoted strings, which carry the sender's own text; None if unbalanced.

    A quote is honoured inside a comment too: Google repeats the envelope sender in one.
    """
    kept: list[str] = []
    depth, quoted, escaped = 0, False, False
    for char in value:
        if escaped:
            escaped = False
        elif char == "\\" and (quoted or depth):
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif quoted:
            continue
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return None
        elif not depth:
            kept.append(char)
    return None if quoted or depth else "".join(kept)


def _from_domain(value: str) -> str:
    """The domain of the one address in a From header; "" for anything else."""
    bare = _bare(value)
    if bare is None or "," in bare or (not bare.isascii() and "<" not in bare):
        return ""
    address = bare.strip()
    if "<" in address or ">" in address:
        name, _, rest = address.partition("<")
        address, closed, after = rest.partition(">")
        if not closed or after.strip() or "@" in name:
            return ""
    found = _ADDRESS.fullmatch(address.strip().lower()) if address.isascii() else None
    return found[1] if found else ""


def _signed(results: str) -> list[str]:
    """The domains Google says signed the message."""
    bare = _bare(results)
    if bare is None:
        return []
    signed: list[str] = []
    for clause in bare.lower().split(";")[1:]:
        words = clause.split()
        if not words or words[0] != "dkim=pass":
            continue
        for word in words[1:]:
            key, _, value = word.partition("=")
            if key in ("header.d", "header.i"):
                signed.append(value.rpartition("@")[2])
    return signed


def _under(domain: str, parent: str) -> bool:
    return domain == parent or domain.endswith(f".{parent}")


def _judged(headers: list[dict[str, str]]) -> str:
    """Google's own verdict: the first of its name in the list, newest first. The rest is noise."""
    for header in headers:
        value = header["value"]
        if header["name"].lower() == "authentication-results":
            words = value.split(";", 1)[0].split()
            if words and words[0].lower() == _JUDGE:
                return value
    return ""


def sender_store(headers: list[dict[str, str]]) -> str | None:
    """The store of the From domain, only when Google saw that domain's signature pass."""
    senders = [h["value"] for h in headers if h["name"].lower() == "from"]
    if len(senders) != 1:
        return None
    domain = _from_domain(senders[0])
    signed = _signed(_judged(headers))
    for store, parents in STORES.items():
        for parent in parents:
            if _under(domain, parent) and any(_under(d, parent) for d in signed):
                return store
    return None
