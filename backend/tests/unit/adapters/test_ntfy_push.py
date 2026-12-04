from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Self

import aiohttp
import pytest

from app.adapters.ntfy.ntfy_push import HTTP_TIMEOUT, NtfyPush

pytestmark = pytest.mark.unit


@dataclass
class FakeResponse:
    status: int

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


@dataclass
class FakeSession:
    reply: FakeResponse | Exception
    calls: list[tuple[str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, dict[str, Any]]]
    )

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def adapter(
    reply: FakeResponse | Exception, token: str | None = None
) -> tuple[NtfyPush, FakeSession]:
    push = NtfyPush("http://ntfy:80/byte", token)
    session = FakeSession(reply)
    push._session = session  # pyright: ignore[reportAttributeAccessIssue, reportPrivateUsage]
    return push, session


async def test_request_shape_with_token() -> None:
    push, session = adapter(FakeResponse(200), "tk_secret")
    assert await push.send("Byte", "remédio", "urgent") is True
    url, kwargs = session.calls[0]
    assert url == "http://ntfy:80/byte"
    assert kwargs["data"] == "remédio".encode()
    assert kwargs["headers"] == {
        "Title": "Byte",
        "Priority": "urgent",
        "Tags": "alarm_clock",
        "Authorization": "Bearer tk_secret",
    }


async def test_no_token_no_authorization_header() -> None:
    push, session = adapter(FakeResponse(200))
    await push.send("Byte", "x", "default")
    assert "Authorization" not in session.calls[0][1]["headers"]
    assert session.calls[0][1]["headers"]["Tags"] == "bell"


@pytest.mark.parametrize("failure", [FakeResponse(403), aiohttp.ClientError(), TimeoutError()])
async def test_failure_is_swallowed_as_false(failure: FakeResponse | Exception) -> None:
    push, _ = adapter(failure)
    assert await push.send("Byte", "x", "default") is False


async def test_session_has_the_short_timeout() -> None:
    push = NtfyPush("http://ntfy:80/byte")
    session = push._http()  # pyright: ignore[reportPrivateUsage]
    assert session.timeout.total == HTTP_TIMEOUT
    await push.aclose()
