from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Self

import aiohttp
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.adapters.firebase.firebase_push import (
    GRANT,
    MAX_NOTICES,
    MAX_PHONES,
    SCOPE,
    FirebasePush,
    Notice,
    ServiceAccount,
    read_key,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

TOKEN_URI = "https://oauth2.test/token"
SEND = "https://fcm.googleapis.com/v1/projects/byte-test/messages:send"
_PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = _PRIVATE.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()
ACCOUNT = ServiceAccount("byte-test", "byte@byte-test.iam", PEM, TOKEN_URI)


@dataclass
class FakeResponse:
    status: int
    body: dict[str, Any] = field(default_factory=dict[str, Any])

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def json(self) -> dict[str, Any]:
        return self.body


@dataclass
class FakeSession:
    phones: dict[str, int] = field(default_factory=dict[str, int])
    fail: Exception | None = None
    calls: list[tuple[str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, dict[str, Any]]]
    )
    tokens_issued: int = 0

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        if self.fail is not None:
            raise self.fail
        if url == TOKEN_URI:
            self.tokens_issued += 1
            return FakeResponse(
                200, {"access_token": f"at-{self.tokens_issued}", "expires_in": 3600}
            )
        return FakeResponse(self.phones.get(kwargs["json"]["message"]["token"], 200))

    def sends(self) -> list[dict[str, Any]]:
        return [kw for url, kw in self.calls if url == SEND]


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def adapter(tmp_path: Path, session: FakeSession, clock: Clock | None = None) -> FirebasePush:
    push = FirebasePush(ACCOUNT, tmp_path / "phones.json", clock=clock or Clock())
    push._session = session  # pyright: ignore[reportAttributeAccessIssue, reportPrivateUsage]
    return push


async def test_only_the_id_and_link_cross_google(tmp_path: Path) -> None:
    session = FakeSession()
    push = adapter(tmp_path, session)
    push.register("phone-a")
    assert await push.send("Documento pronto", "Relatório secreto", "default", "document:abc")

    (url, grant), send = session.calls
    assert url == TOKEN_URI
    assert grant["data"]["grant_type"] == GRANT
    claims = jwt.decode(
        grant["data"]["assertion"],
        _PRIVATE.public_key(),
        algorithms=["RS256"],
        audience=TOKEN_URI,
        options={"verify_iat": False},  # the test clock runs ahead of the real one
    )
    assert claims["iss"] == "byte@byte-test.iam"
    assert claims["scope"] == SCOPE
    assert send[0] == SEND
    assert send[1]["headers"] == {"Authorization": "Bearer at-1"}
    message = send[1]["json"]["message"]
    notice_id = message["data"]["id"]
    assert message == {
        "token": "phone-a",
        "data": {"id": notice_id, "link": "document:abc", "priority": "default"},
        "android": {"priority": "HIGH", "ttl": "86400s"},
    }
    assert "Relatório" not in json.dumps(send[1]["json"])
    assert push.notice(notice_id) == Notice(
        notice_id,
        "Documento pronto",
        "Relatório secreto",
        "default",
        "document:abc",
        1_800_000_000.0,
    )


async def test_the_access_token_is_reused_until_close_to_expiry(tmp_path: Path) -> None:
    session, clock = FakeSession(), Clock()
    push = adapter(tmp_path, session, clock)
    push.register("phone-a")
    await push.send("a", "b", "default")
    await push.send("a", "b", "default")
    assert session.tokens_issued == 1
    clock.now += 3400
    await push.send("a", "b", "urgent")
    assert session.tokens_issued == 2
    assert session.sends()[-1]["headers"] == {"Authorization": "Bearer at-2"}
    assert session.sends()[-1]["json"]["message"]["data"]["link"] == ""


async def test_an_unregistered_phone_is_dropped_for_good(tmp_path: Path) -> None:
    session = FakeSession(phones={"old": 404})
    push = adapter(tmp_path, session)
    push.register("old")
    push.register("new")
    assert await push.send("a", "b", "default")
    assert json.loads((tmp_path / "phones.json").read_text()) == ["new"]
    fresh = FakeSession()
    await adapter(tmp_path, fresh).send("a", "b", "default")
    assert [kw["json"]["message"]["token"] for kw in fresh.sends()] == ["new"]


async def test_a_refused_access_token_is_fetched_again_next_time(tmp_path: Path) -> None:
    session = FakeSession(phones={"phone-a": 401})
    push = adapter(tmp_path, session)
    push.register("phone-a")
    assert not await push.send("a", "b", "default")
    await push.send("a", "b", "default")
    assert session.tokens_issued == 2


async def test_without_a_phone_nothing_is_sent_but_the_notice_is_kept(tmp_path: Path) -> None:
    session = FakeSession()
    push = adapter(tmp_path, session)
    assert not await push.send("Servidor", "disco cheio", "urgent", "system")
    assert session.calls == []
    assert len(push._notices) == 1  # pyright: ignore[reportPrivateUsage]


async def test_network_failures_never_raise(tmp_path: Path) -> None:
    push = adapter(tmp_path, FakeSession(fail=aiohttp.ClientError("down")))
    push.register("phone-a")
    assert not await push.send("a", "b", "default")
    push = adapter(tmp_path, FakeSession(fail=TimeoutError()))
    assert not await push.send("a", "b", "default")


async def test_phones_dedup_and_keep_the_newest(tmp_path: Path) -> None:
    push = adapter(tmp_path, FakeSession())
    for n in range(MAX_PHONES + 2):
        push.register(f"p{n}")
    push.register("p3")
    saved = json.loads((tmp_path / "phones.json").read_text())
    assert saved == ["p2", "p4", "p5", "p6", "p3"]


async def test_only_the_newest_notices_are_kept(tmp_path: Path) -> None:
    session = FakeSession()
    push = adapter(tmp_path, session)
    push.register("phone-a")
    for n in range(MAX_NOTICES + 1):
        await push.send(f"t{n}", "b", "default")
    ids = [kw["json"]["message"]["data"]["id"] for kw in session.sends()]
    assert push.notice(ids[0]) is None
    notice = push.notice(ids[-1])
    assert notice is not None
    assert notice.title == f"t{MAX_NOTICES}"


def test_read_key_never_echoes_the_file(tmp_path: Path) -> None:
    key = tmp_path / "firebase.json"
    key.write_text(
        json.dumps({"project_id": "p", "client_email": "e", "private_key": "k"}),
    )
    assert read_key(key) == ServiceAccount("p", "e", "k", "https://oauth2.googleapis.com/token")
    key.write_text('{"private_key": "super-secret"}')
    with pytest.raises(ValueError, match=r"^chave do Firebase inválida$"):
        read_key(key)
    key.write_text("super-secret")
    with pytest.raises(ValueError, match=r"^chave do Firebase inválida$"):
        read_key(key)
