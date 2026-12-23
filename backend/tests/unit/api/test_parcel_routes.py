from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.files.json_parcels import JsonParcelStore
from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_state import JsonState
from app.api import deps
from app.api.errors import install_error_handlers
from app.api.parcels import router
from app.application.parcels import ParcelService
from app.application.phone_notices import PhoneNotices
from app.domain.exceptions import UnsafeUrlError
from app.domain.parcels import Attribution, ParcelStatus as S, Sighting
from app.ports.parcels import ParcelLinkPort, ParcelSourcePort
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from app.domain.parcels import Parcel

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}
P = "/api/v1/parcels"
NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
CODE = "AB123456789BR"


class Tracker(ParcelSourcePort):
    name = "tracker"
    attribution = Attribution("Rastreio por X", "https://x.test")

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        return [Sighting("tracker", S.EM_TRANSITO, now, code=p.code) for p in parcels]


class Env:
    def __init__(self, tmp_path: Path, *sources: ParcelSourcePort) -> None:
        self.now = NOW
        self.file = tmp_path / "parcels.json"
        self.service = ParcelService(
            JsonParcelStore(self.file),
            sources,
            JsonReminderStore(tmp_path / "r.json"),
            lambda: self.now,
            RecordingLogger(),
        )
        self.log = RecordingLogger()
        self.state = JsonState(tmp_path / "state")
        self.notices = PhoneNotices(self.service, self.state, lambda: self.now, self.log)
        app = FastAPI()
        install_error_handlers(app)
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[deps.get_settings] = make_settings
        app.dependency_overrides[deps.get_parcels] = lambda: self.service
        app.dependency_overrides[deps.get_phone_notices] = lambda: self.notices
        self.api = TestClient(app)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_every_route_needs_the_token(env: Env) -> None:
    for method, path in (
        ("get", P),
        ("post", P),
        ("post", f"{P}/refresh"),
        ("post", f"{P}/notification"),
        ("delete", f"{P}/abc"),
    ):
        assert env.api.request(method, path).status_code == 401


def test_add_list_delete(env: Env) -> None:
    assert env.api.get(P, headers=AUTH).json() == {
        "items": [],
        "sources": [],
        "attribution": None,
    }
    made = env.api.post(P, headers=AUTH, json={"value": CODE, "label": "Fone"})
    assert made.status_code == 200
    item = made.json()
    assert item == {
        "id": item["id"],
        "label": "Fone",
        "product": "",
        "store": "",
        "order": "",
        "code": CODE,
        "url": "",
        "status": "desconhecido",
        "eta": None,
        "updated": "2026-12-23T15:00:00Z",
        "delivered_at": None,
        "note": "",
        "sources": ["manual"],
    }
    assert env.api.post(P, headers=AUTH, json={"value": CODE}).json()["id"] == item["id"]
    assert [i["id"] for i in env.api.get(P, headers=AUTH).json()["items"]] == [item["id"]]
    assert env.api.delete(f"{P}/{item['id']}", headers=AUTH).status_code == 204
    missing = env.api.delete(f"{P}/{item['id']}", headers=AUTH)
    assert (missing.status_code, missing.json()["detail"]) == (404, "Encomenda não encontrada")


@pytest.mark.parametrize(
    "body",
    [{"value": "oi"}, {}, {"value": "x" * 2001}, {"value": CODE, "label": "x" * 81}],
)
def test_a_bad_value_is_422(env: Env, body: dict[str, str]) -> None:
    assert env.api.post(P, headers=AUTH, json=body).status_code == 422


def test_refresh_reads_the_sources_once_a_minute(tmp_path: Path) -> None:
    env = Env(tmp_path, Tracker())
    env.api.post(P, headers=AUTH, json={"value": CODE})
    body = env.api.post(f"{P}/refresh", headers=AUTH).json()
    assert body["items"][0]["status"] == "em_transito"
    assert body["sources"] == [
        {"name": "tracker", "ok": True, "checked_at": "2026-12-23T15:00:00Z"}
    ]
    assert body["attribution"] == {"text": "Rastreio por X", "url": "https://x.test"}
    soon = env.api.post(f"{P}/refresh", headers=AUTH)
    assert (soon.status_code, soon.json()["detail"]) == (
        429,
        "acabei de atualizar; espere um minuto",
    )
    env.now = NOW + timedelta(minutes=1)
    assert env.api.post(f"{P}/refresh", headers=AUTH).status_code == 200


def test_an_unreadable_file_is_500(env: Env) -> None:
    env.file.write_text("{", encoding="utf-8")
    assert env.api.get(P, headers=AUTH).status_code == 500
    assert env.api.post(P, headers=AUTH, json={"value": CODE}).status_code == 500
    assert env.file.read_text(encoding="utf-8") == "{"


class Pages(ParcelLinkPort):
    name = "link"

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        return []

    async def probe(self, url: str) -> str:
        if "privado" in url:
            raise UnsafeUrlError("x")
        return "essa página pede login"


def test_a_link_is_refused_or_listed_with_a_note(tmp_path: Path) -> None:
    env = Env(tmp_path, Pages())
    refused = env.api.post(P, headers=AUTH, json={"value": "https://privado.test/"})
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "não abro esse link: ele não leva a uma página pública",
    )
    made = env.api.post(P, headers=AUTH, json={"value": "https://loja.test/"})
    assert (made.status_code, made.json()["note"]) == (200, "essa página pede login")
    assert len(env.api.get(P, headers=AUTH).json()["items"]) == 1


N = f"{P}/notification"


def notice(title: str = "Pedido enviado", text: str = "", **over: object) -> dict[str, object]:
    body: dict[str, object] = {"store": "amazon", "title": title, "text": text}
    return body | {"at": NOW.isoformat()} | over


def test_a_notice_becomes_a_parcel_and_the_phone_a_source(env: Env) -> None:
    assert env.api.get(P, headers=AUTH).json()["sources"] == []
    sent = env.api.post(N, headers=AUTH, json=notice(text="Pedido 701-1234567-1234567"))
    assert (sent.status_code, sent.content) == (204, b"")
    body = env.api.get(P, headers=AUTH).json()
    assert [(i["status"], i["sources"]) for i in body["items"]] == [("enviado", ["notificacao"])]
    assert body["sources"] == [
        {"name": "notificacao", "ok": True, "checked_at": "2026-12-23T15:00:00Z"}
    ]
    assert env.api.post(N, headers=AUTH, json=notice("Promoção")).status_code == 204


@pytest.mark.parametrize(
    "body",
    [
        notice("SEGREDO" + "x" * 200),
        notice(text="SEGREDO" + "x" * 500),
        notice("SEGREDO", "SEGREDO", at="2026-12-23T15:00:00"),
        notice("SEGREDO", "SEGREDO", at=int(NOW.timestamp())),
        notice("SEGREDO", "SEGREDO", at=(NOW - timedelta(hours=25)).isoformat()),
        notice("SEGREDO", "SEGREDO", at=(NOW + timedelta(minutes=6)).isoformat()),
        notice("SEGREDO", store="shopee"),
        notice("SEGREDO", extra="SEGREDO"),
        {"store": "amazon", "title": "SEGREDO", "text": "SEGREDO"},
    ],
)
def test_a_malformed_or_old_notice_is_422_and_is_not_echoed(
    env: Env, body: dict[str, object]
) -> None:
    refused = env.api.post(N, headers=AUTH, json=body)
    assert refused.status_code == 422
    assert "SEGREDO" not in refused.text


@pytest.mark.parametrize("shift", [timedelta(hours=-24), timedelta(minutes=5)])
def test_the_edges_of_the_window_are_taken(env: Env, shift: timedelta) -> None:
    body = notice(at=(NOW + shift).isoformat())
    assert env.api.post(N, headers=AUTH, json=body).status_code == 204


def test_a_lone_surrogate_is_not_a_500(env: Env) -> None:
    raw = b'{"store":"amazon","title":"\\ud800","text":"","at":"2026-12-23T15:00:00Z"}'
    assert env.api.post(N, headers=AUTH, content=raw).status_code in (204, 422)


def test_the_sixty_first_notice_of_an_hour_is_429(env: Env) -> None:
    for i in range(60):
        assert env.api.post(N, headers=AUTH, json=notice(f"n{i}")).status_code == 204
    assert env.api.post(N, headers=AUTH, json=notice("mais")).status_code == 429
    env.now = NOW + timedelta(hours=1)
    assert env.api.post(N, headers=AUTH, json=notice("mais")).status_code == 204
