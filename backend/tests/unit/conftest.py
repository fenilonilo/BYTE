"""Unit tests stay on this machine."""

from __future__ import annotations

import ipaddress
import socket
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

_LOOKUP = socket.getaddrinfo


def _local(host: str | bytes | None) -> bool:
    if host is None:
        return True
    name = host.decode() if isinstance(host, bytes) else host
    if name in ("", "localhost", socket.gethostname()):
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True  # an address is not a name: nothing is looked up


@pytest.fixture(autouse=True)
def no_name_lookups(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fails at teardown too: the code under test may swallow the error raised in the call."""
    asked: list[str] = []

    def guarded(host: str | bytes | None, *args: Any, **kwargs: Any) -> Any:
        if not _local(host):
            asked.append(str(host))
            raise socket.gaierror(f"unit test looked up {host!r}")
        return _LOOKUP(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)
    yield
    if asked:
        pytest.fail(f"unit test went to the network, looked up: {sorted(set(asked))}")
