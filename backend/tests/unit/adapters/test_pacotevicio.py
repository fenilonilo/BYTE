from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from pydantic import SecretStr

from app.adapters.memory.in_memory_state import InMemoryState
from app.adapters.pacotevicio import tracker as module
from app.adapters.pacotevicio.tracker import PacoteVicioTracker
from app.application.parcels import SOURCE_TIMEOUT
from app.domain.exceptions import ParcelSourceError, StateError
from app.domain.parcels import Parcel, ParcelStatus as S, QuotaState
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
CODE = "AB123456789BR"
KEY = "pv_test_key_123"
MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def body(status: object = "in_transit", **extra: object) -> dict[str, object]:
    """Recorded shape of GET /v1/track/{code}."""
    return {
        "tracking_code": "SOMETHING-ELSE",
        "courier": "correios",
        "status": status,
        "status_updated_at": "2026-12-23T12:00:00Z",
        "estimated_delivery": {"type": "range", "from_date": "2026-12-24", "to_date": "2026-12-28"},
        "delivered_at": None,
        "events": [
            {"timestamp": "2026-12-20T09:00:00Z", "status": "unknown", "description": "x"},
            {"timestamp": "2026-12-22T09:00:00Z", "status": status, "description": "y"},
        ],
        **extra,
    }


def error(code: str) -> dict[str, object]:
    return {"error": {"code": code, "message": "do not rely on me"}}


Reply = tuple[int, object, dict[str, str]]


class Vendor:
    def __init__(self) -> None:
        self.reply: Reply = (200, body(), {})
        self.replies: list[Reply] = []  # used first, one a request
        self.delay = 0.0
        self.seen: list[tuple[str, str | None]] = []
        self.state = InMemoryState()
        self.sent_on_arrival: list[int] = []

    async def handle(self, request: web.Request) -> web.Response:
        self.seen.append((request.raw_path, request.headers.get("X-API-Key")))
        stored: Any = await self.state.read("pacotevicio")
        self.sent_on_arrival.append(len(stored.get("sent", [])))
        status, payload, headers = self.replies.pop(0) if self.replies else self.reply
        if self.delay:
            await asyncio.sleep(self.delay)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return web.Response(status=status, text=text, headers=headers)


class Kit:
    def __init__(self, vendor: Vendor, url: str) -> None:
        self.vendor, self.url = vendor, url
        self.log = RecordingLogger()
        self.made: list[PacoteVicioTracker] = []
        self.tracker = self.new()

    def new(self) -> PacoteVicioTracker:
        """A restart: same state."""
        tracker = PacoteVicioTracker(SecretStr(KEY), self.vendor.state, self.log, self.url)
        self.made.append(tracker)
        return tracker


@pytest.fixture
async def kit() -> AsyncIterator[Kit]:
    vendor = Vendor()
    app = web.Application()
    app.router.add_get("/{tail:.*}", vendor.handle)
    async with TestServer(app, host="127.0.0.1") as server:
        made = Kit(vendor, str(server.make_url("/v1/track/")))
        yield made
        for tracker in made.made:
            await tracker.aclose()


def parcel(code: str = CODE, status: S = S.DESCONHECIDO, **f: Any) -> Parcel:
    return Parcel(f"id-{code}", updated=f.pop("updated", NOW - DAY), code=code, status=status, **f)


def many(n: int, status: S = S.DESCONHECIDO) -> list[Parcel]:
    return [parcel(f"AB{i:09d}BR", status) for i in range(n)]


async def seed(kit: Kit, sent: list[datetime], **f: object) -> None:
    value: dict[str, object] = {
        "sent": [t.isoformat() for t in sent],
        "asked": {},
        "missing": {},
        "dropped": [],
        "rest_until": None,
    }
    await kit.vendor.state.write("pacotevicio", {**value, **f})


async def test_one_reading(kit: Kit) -> None:
    (seen,) = await kit.tracker.fetch([parcel()], NOW)
    assert kit.vendor.seen == [(f"/v1/track/{CODE}", KEY)]
    assert kit.vendor.sent_on_arrival == [1]  # recorded before it is sent
    assert (seen.source, seen.code, seen.status) == ("pacotevicio", CODE, S.EM_TRANSITO)
    assert seen.at == datetime(2026, 12, 23, 12, tzinfo=UTC)
    assert (seen.eta, seen.note, seen.store) == (date(2026, 12, 28), "", "")


async def test_the_code_is_one_path_segment(kit: Kit) -> None:
    await kit.tracker.fetch([parcel("A/B?C#1234")], NOW)
    assert kit.vendor.seen[0][0] == "/v1/track/A%2FB%3FC%231234"


@pytest.mark.parametrize(
    ("word", "status", "note"),
    [
        ("pending", S.PEDIDO, ""),
        ("collected", S.ENVIADO, ""),
        ("in_transit", S.EM_TRANSITO, ""),
        ("out_for_delivery", S.SAIU_PARA_ENTREGA, ""),
        ("delivered", S.ENTREGUE, ""),
        ("exception", S.PROBLEMA, ""),
        ("returned", S.PROBLEMA, ""),
        ("tax", S.PROBLEMA, ""),
        ("available_for_pickup", S.SAIU_PARA_ENTREGA, "aguardando retirada"),
        ("unknown", S.DESCONHECIDO, ""),
        ("teleported", S.DESCONHECIDO, ""),
    ],
)
async def test_status_words(kit: Kit, word: str, status: S, note: str) -> None:
    kit.vendor.reply = (200, body(word), {})
    (seen,) = await kit.tracker.fetch([parcel()], NOW)
    assert (seen.status, seen.note) == (status, note)


@pytest.mark.parametrize(
    ("extra", "at"),
    [
        ({"status_updated_at": None, "delivered_at": "2026-12-21T10:00:00Z"}, 21),
        ({"status_updated_at": None}, 22),
        ({"status_updated_at": "yesterday"}, 22),
        ({"status_updated_at": "2026-12-23T10:00:00"}, 22),  # naive
    ],
)
async def test_when_it_happened(kit: Kit, extra: dict[str, object], at: int) -> None:
    kit.vendor.reply = (200, body(**extra), {})
    (seen,) = await kit.tracker.fetch([parcel()], NOW)
    assert (seen.at.day, seen.status) == (at, S.EM_TRANSITO)


async def test_without_a_time_only_the_date_is_used(kit: Kit) -> None:
    kit.vendor.reply = (200, body(status_updated_at=None, events=[]), {})
    (seen,) = await kit.tracker.fetch([parcel()], NOW)
    assert (seen.status, seen.at, seen.eta) == (S.DESCONHECIDO, NOW, date(2026, 12, 28))
    kit.vendor.reply = (
        200,
        body(status_updated_at=None, events=[], estimated_delivery=None),
        {},
    )
    assert list(await kit.tracker.fetch([parcel()], NOW + 7 * HOUR)) == []


async def test_the_synthetic_event_does_not_date_the_news(kit: Kit) -> None:
    first = {"timestamp": "2026-12-23T14:59:00Z", "status": "unknown", "description": "x"}
    kit.vendor.reply = (200, body("pending", status_updated_at=None, events=[first]), {})
    (seen,) = await kit.tracker.fetch([parcel()], NOW)
    assert (seen.status, seen.at, seen.eta) == (S.DESCONHECIDO, NOW, date(2026, 12, 28))


@pytest.mark.parametrize(
    ("status", "note", "after"),
    [
        (S.EM_TRANSITO, "", 6 * HOUR),
        (S.SAIU_PARA_ENTREGA, "", 2 * HOUR),
        (S.SAIU_PARA_ENTREGA, "aguardando retirada", 6 * HOUR),
    ],
)
async def test_how_often_one_code_is_asked(
    kit: Kit, status: S, note: str, after: timedelta
) -> None:
    listed = [parcel(status=status, note=note)]
    await kit.tracker.fetch(listed, NOW)
    await kit.tracker.fetch(listed, NOW + after - MINUTE)
    assert len(kit.vendor.seen) == 1
    await kit.tracker.fetch(listed, NOW + after)
    assert len(kit.vendor.seen) == 2


async def test_delivered_and_codeless_are_never_asked(kit: Kit) -> None:
    listed = [parcel(status=S.ENTREGUE), parcel("", url="https://x.test/1")]
    assert list(await kit.tracker.fetch(listed, NOW)) == []
    assert kit.vendor.seen == []


async def test_eight_a_run_out_for_delivery_then_waiting_longest(kit: Kit) -> None:
    listed = [*many(9), parcel("ZZ999999999BR", S.SAIU_PARA_ENTREGA)]
    await kit.tracker.fetch(listed, NOW)
    assert len(kit.vendor.seen) == 8
    assert kit.vendor.seen[0][0].endswith("ZZ999999999BR")
    await kit.tracker.fetch(listed, NOW)  # same minute: the vendor takes 10 a minute
    assert len(kit.vendor.seen) == 8
    await kit.tracker.fetch(listed, NOW + 30 * MINUTE)
    assert [path[-13:] for path, _ in kit.vendor.seen[8:]] == ["AB000000007BR", "AB000000008BR"]


async def test_thirty_a_day_and_950_in_30_days_survive_a_restart(kit: Kit) -> None:
    await seed(kit, [NOW - HOUR] * 29)
    await kit.tracker.fetch(many(3), NOW)
    assert len(kit.vendor.seen) == 1
    with pytest.raises(ParcelSourceError):
        await kit.new().fetch(many(3), NOW + 2 * MINUTE)
    await kit.new().fetch(many(3), NOW + DAY)
    assert len(kit.vendor.seen) == 4

    await seed(kit, [NOW - 2 * DAY] * 950)
    with pytest.raises(ParcelSourceError):
        await kit.new().fetch(many(3), NOW)
    assert await kit.new().status(NOW) == QuotaState(False, None, 950, True)
    await kit.new().fetch(many(1), NOW + 29 * DAY)
    assert len(kit.vendor.seen) == 5


async def test_a_404_waits_12_hours_and_is_given_up_after_10_days(kit: Kit) -> None:
    kit.vendor.reply = (404, error("tracking_not_found"), {})
    listed = [parcel(status=S.SAIU_PARA_ENTREGA)]
    assert list(await kit.tracker.fetch(listed, NOW)) == []
    await kit.tracker.fetch(listed, NOW + 11 * HOUR)
    assert len(kit.vendor.seen) == 1
    await kit.tracker.fetch(listed, NOW + 12 * HOUR)
    await kit.new().fetch(listed, NOW + 10 * DAY)
    await kit.new().fetch(listed, NOW + 20 * DAY)
    assert len(kit.vendor.seen) == 3


async def test_an_answer_clears_the_404(kit: Kit) -> None:
    kit.vendor.replies = [(404, error("tracking_not_found"), {})]
    await kit.tracker.fetch([parcel()], NOW)
    await kit.tracker.fetch([parcel()], NOW + 12 * HOUR)
    kit.vendor.reply = (404, error("tracking_not_found"), {})
    await kit.tracker.fetch([parcel()], NOW + 11 * DAY)
    await kit.tracker.fetch([parcel()], NOW + 12 * DAY)
    assert len(kit.vendor.seen) == 4


async def test_cpf_is_noted_once_and_never_sent(kit: Kit) -> None:
    kit.vendor.reply = (422, error("document_required"), {})
    known = parcel(status=S.ENVIADO)
    (seen,) = await kit.tracker.fetch([known], NOW)
    assert (seen.status, seen.at) == (S.ENVIADO, known.updated)
    assert seen.note == "a transportadora pede CPF; acompanhe pelo site"
    assert "?" not in kit.vendor.seen[0][0]
    assert list(await kit.tracker.fetch([known], NOW + DAY)) == []
    assert len(kit.vendor.seen) == 1


async def test_an_invalid_code_is_given_up_at_once(kit: Kit) -> None:
    kit.vendor.reply = (400, error("invalid_tracking_code"), {})
    await kit.tracker.fetch([parcel()], NOW)
    await kit.tracker.fetch([parcel()], NOW + DAY)
    assert len(kit.vendor.seen) == 1


async def test_an_unknown_courier_is_like_a_404(kit: Kit) -> None:
    kit.vendor.reply = (422, error("courier_not_detected"), {})
    await kit.tracker.fetch([parcel()], NOW)
    await kit.tracker.fetch([parcel()], NOW + 11 * HOUR)
    await kit.tracker.fetch([parcel()], NOW + 12 * HOUR)
    assert len(kit.vendor.seen) == 2


async def test_a_refused_key_stops_until_the_restart(kit: Kit) -> None:
    kit.vendor.reply = (401, error("unauthorized"), {})
    for hours in (0, 24):
        with pytest.raises(ParcelSourceError):
            await kit.tracker.fetch([parcel()], NOW + hours * HOUR)
    assert len(kit.vendor.seen) == 1
    assert (await kit.tracker.status(NOW)).refused
    assert not (await kit.new().status(NOW)).refused


@pytest.mark.parametrize(
    ("status", "code", "headers", "until"),
    [
        (429, "rate_limit_exceeded", {"Retry-After": "600"}, NOW + 10 * MINUTE),
        (429, "rate_limit_exceeded", {}, datetime(2026, 12, 24, tzinfo=UTC)),
        (429, "quota_exceeded", {"Retry-After": "60"}, datetime(2026, 12, 24, tzinfo=UTC)),
        (429, "rate_limit_exceeded", {"Retry-After": "9" * 30}, NOW + DAY),
        (503, "unavailable", {"Retry-After": "600"}, NOW + 10 * MINUTE),
        (503, "unavailable", {}, None),
    ],
)
async def test_resting(
    kit: Kit, status: int, code: str, headers: dict[str, str], until: datetime | None
) -> None:
    kit.vendor.reply = (status, error(code), headers)
    with pytest.raises(ParcelSourceError):
        await kit.tracker.fetch(many(3), NOW)
    assert len(kit.vendor.seen) == 1  # the run stops there
    assert (await kit.new().status(NOW)).resting_until == until
    if until is None:
        return
    kit.vendor.reply = (200, body(), {})
    with pytest.raises(ParcelSourceError):
        await kit.new().fetch(many(3), until - MINUTE)
    assert await kit.new().fetch(many(3), until)


@pytest.mark.parametrize(
    "reply",
    [
        (504, error("timeout"), {}),
        (500, "<html>", {}),
        (200, "<html>", {}),
        (200, "[1]", {}),
        (200, " " * (module.MAX_BYTES + 1), {}),
        (302, "", {"Location": "/elsewhere"}),
        (404, "no such route", {}),
    ],
    ids=["504", "500", "html", "list", "too-big", "redirect", "bare-404"],
)
async def test_a_bad_answer_is_a_source_error(kit: Kit, reply: Reply) -> None:
    kit.vendor.reply = reply
    with pytest.raises(ParcelSourceError):
        await kit.tracker.fetch(many(3), NOW)
    assert len(kit.vendor.seen) == 1


async def test_what_was_read_before_a_failure_is_kept(kit: Kit) -> None:
    kit.vendor.replies = [(200, body(), {}), (200, body(), {}), (500, "", {})]
    assert len(await kit.tracker.fetch(many(5), NOW)) == 2
    assert kit.log.names() == ["parcels.tracker_failed"]
    told = repr(kit.log.events)
    assert "AB0" not in told and KEY not in told


async def test_a_timeout(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "TIMEOUT", 0.05)
    kit.vendor.delay = 1.0
    with pytest.raises(ParcelSourceError):
        await kit.tracker.fetch(many(3), NOW)
    assert len(kit.vendor.seen) == 1


async def test_a_slow_vendor_keeps_what_was_read(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    assert module.RUN_SECONDS + module.TIMEOUT < SOURCE_TIMEOUT
    monkeypatch.setattr(module, "RUN_SECONDS", 0.05)
    kit.vendor.delay = 0.1
    assert len(await kit.tracker.fetch(many(3), NOW)) == 1
    assert len(kit.vendor.seen) == 1


@pytest.mark.parametrize("bad", [{"sent": 3}, {"other": 1}, None], ids=["type", "shape", "error"])
async def test_a_state_that_cannot_be_read_means_no_request(
    kit: Kit, bad: dict[str, object] | None
) -> None:
    class Broken(InMemoryState):
        written = 0

        async def read(self, key: str) -> dict[str, object]:
            if bad is None:
                raise StateError("x")
            return bad

        async def write(self, key: str, value: Mapping[str, object]) -> None:
            self.written += 1

    kit.vendor.state = state = Broken()
    tracker = kit.new()
    with pytest.raises(ParcelSourceError):
        await tracker.fetch([parcel()], NOW)
    with pytest.raises(ParcelSourceError):
        await tracker.status(NOW)
    assert (kit.vendor.seen, state.written) == ([], 0)


async def test_a_request_that_cannot_be_recorded_is_not_sent(kit: Kit) -> None:
    class ReadOnly(InMemoryState):
        async def write(self, key: str, value: Mapping[str, object]) -> None:
            raise StateError("full")

    kit.vendor.state = ReadOnly()
    with pytest.raises(ParcelSourceError):
        await kit.new().fetch([parcel()], NOW)
    assert kit.vendor.seen == []


async def test_only_listed_codes_are_kept(kit: Kit) -> None:
    kit.vendor.reply = (404, error("tracking_not_found"), {})
    await kit.tracker.fetch(many(2), NOW)
    await kit.tracker.fetch(many(1), NOW + HOUR)
    stored: Any = await kit.vendor.state.read("pacotevicio")
    assert list(stored["asked"]) == list(stored["missing"]) == ["AB000000000BR"]
    assert len(stored["sent"]) == 2  # the budget stays


def test_it_credits_the_vendor() -> None:
    credit = PacoteVicioTracker.attribution
    assert credit is not None
    assert (credit.text, credit.url) == (
        "Rastreio fornecido por PacoteVicio.dev",
        "https://pacotevicio.dev",
    )
