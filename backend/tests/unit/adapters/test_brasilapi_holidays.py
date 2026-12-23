from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING, Self

import aiohttp
import pytest

from app.adapters.brasilapi.holidays import MAX_BYTES, TIMEOUT, BrasilApiHolidays
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.unavailable import UnavailableHolidays
from app.domain.exceptions import HolidayError
from app.domain.holidays import Holiday
from tests.contracts.holiday_contract import HolidayPortContract

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = pytest.mark.unit

# recorded shape of GET /api/feriados/v1/2026
RECORDED = [
    {"date": "2026-02-16", "name": "Carnaval", "type": "national", "weekday": "segunda-feira"},
    {"date": "2026-02-17", "name": "Carnaval", "type": "national", "weekday": "terça-feira"},
    {"date": "2026-04-05", "name": "Páscoa", "type": "national", "weekday": "domingo"},
    {"date": "2026-12-25", "name": "Natal", "type": "national", "weekday": "sexta-feira"},
]


class FakeContent:
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        step = min(size, 7)  # short reads, as a socket gives them
        for start in range(0, len(self.body), step):
            yield self.body[start : start + step]


class FakeResponse:
    def __init__(self, body: object, status: int = 200) -> None:
        self.status = status
        self.content = FakeContent(body if isinstance(body, bytes) else json.dumps(body).encode())

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class FakeSession:
    def __init__(self, reply: FakeResponse | Exception) -> None:
        self.reply = reply
        self.urls: list[str] = []

    def get(self, url: str) -> FakeResponse:
        self.urls.append(url)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def adapter(
    reply: FakeResponse | Exception, session: FakeSession | None = None
) -> BrasilApiHolidays:
    port = BrasilApiHolidays()
    port._session = session or FakeSession(reply)  # pyright: ignore[reportAttributeAccessIssue, reportPrivateUsage]
    return port


class TestBrasilApi(HolidayPortContract):
    def make(self) -> BrasilApiHolidays:
        return adapter(FakeResponse(RECORDED))


class TestInMemory(HolidayPortContract):
    def make(self) -> InMemoryHolidays:
        return InMemoryHolidays([Holiday(date(2026, 12, 25), "Natal")])


async def test_names_and_dates_are_kept_as_given() -> None:
    reply = FakeResponse(RECORDED)
    session = FakeSession(reply)
    found = await adapter(reply, session).national(2026)
    assert [(h.day.isoformat(), h.name) for h in found][:3] == [
        ("2026-02-16", "Carnaval"),
        ("2026-02-17", "Carnaval"),
        ("2026-04-05", "Páscoa"),
    ]
    assert session.urls[0].endswith("/2026")


async def test_items_that_do_not_parse_are_ignored() -> None:
    body = [
        "x",
        {"name": "sem data"},
        {"date": "2026-13-01", "name": "mês errado"},
        {"date": "2025-12-25", "name": "outro ano"},
        {"date": "2026-01-01", "name": "  "},
        {"date": "2026-05-01", "name": 5},
        RECORDED[-1],
    ]
    assert await adapter(FakeResponse(body)).national(2026) == (
        Holiday(date(2026, 12, 25), "Natal"),
    )


@pytest.mark.parametrize(
    "reply",
    [
        FakeResponse(RECORDED, status=500),
        FakeResponse(b"<html>"),
        FakeResponse({"message": "x"}),
        FakeResponse([]),  # an empty year must never be cached as fact
        FakeResponse(b"[" + b" " * MAX_BYTES + b"]"),
        aiohttp.ClientConnectionError("down"),
        TimeoutError(),
    ],
    ids=["status", "html", "object", "empty", "too-big", "network", "timeout"],
)
async def test_a_bad_answer_is_a_holiday_error(reply: FakeResponse | Exception) -> None:
    with pytest.raises(HolidayError):
        await adapter(reply).national(2026)


async def test_the_missing_extra_stand_in_fails_instead_of_answering_nothing() -> None:
    with pytest.raises(HolidayError):
        await UnavailableHolidays().national(2026)


def test_the_call_is_bounded_to_five_seconds() -> None:
    assert TIMEOUT == 5.0
