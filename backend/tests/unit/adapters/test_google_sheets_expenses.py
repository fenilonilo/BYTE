from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, Self

import aiohttp
import pytest

from app.adapters.google.google_sheets_expenses import (
    GoogleSheetsExpenses,
    parse_amount_cents,
    parse_date,
    parse_rows,
    tab_name,
)
from app.domain.exceptions import ExpensesError
from tests.contracts.expenses_contract import ExpensesPortContract

if TYPE_CHECKING:
    from app.ports.expenses import ExpensesPort

TOKEN = {"access_token": "at", "expires_in": 3600}


@dataclass
class FakeResponse:
    status: int
    body: dict[str, Any] = field(default_factory=dict[str, Any])
    content_type: str = "application/json"

    async def json(self) -> dict[str, Any]:
        return self.body

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


@dataclass
class FakeSheets:
    """Stateful stand-in for the token endpoint and the Sheets values API."""

    tabs: dict[str, list[list[Any]]] = field(default_factory=dict[str, list[list[Any]]])
    calls: list[tuple[str, str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, str, dict[str, Any]]]
    )
    fail: Exception | None = None
    status: int = 200

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self.request("POST", url, **kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        if url.endswith("/token"):
            return FakeResponse(200, TOKEN)
        if self.fail is not None:
            raise self.fail
        if self.status != 200:
            return FakeResponse(self.status)
        tab = url.split("/values/")[1].split("%21", maxsplit=1)[0]
        rows = self.tabs.setdefault(tab, [])
        if method == "POST":
            for row in kwargs["json"]["values"]:
                rows.append([str(c).replace(".", ",") for c in row])
            return FakeResponse(200, {})
        return FakeResponse(200, {"values": rows})


def make(
    monkeypatch: pytest.MonkeyPatch, tab: str = "Gastos", columns: tuple[str, ...] | None = None
) -> tuple[GoogleSheetsExpenses, FakeSheets]:
    fake = FakeSheets()
    adapter = GoogleSheetsExpenses(
        "cid",
        "secret",
        "refresh",
        "sheet1",
        tab=tab,
        columns=columns or ("data", "descricao", "categoria", "valor"),
    )
    monkeypatch.setattr(adapter, "_http", lambda: fake)
    return adapter, fake


class TestSheetsContract(ExpensesPortContract):
    @pytest.fixture(autouse=True)
    def _mp(self, monkeypatch: pytest.MonkeyPatch) -> None:  # pyright: ignore[reportUnusedFunction]
        self.mp = monkeypatch

    def make(self) -> ExpensesPort:
        adapter, _ = make(self.mp)
        return adapter


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("R$ 1.234,56", 123456),
        ("1234.56", 123456),
        ("12,5", 1250),
        ("1.234", 123400),
        ("12.50", 1250),
        ("50", 5000),
        ("R$ 0,99", 99),
        ("valor", None),
        ("", None),
        ("-", None),
        ("1,2,3x", None),
    ],
)
def test_parse_amount(text: str, expected: int | None) -> None:
    assert parse_amount_cents(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("05/10/2026", date(2026, 10, 5)),
        ("5/1/2026", date(2026, 1, 5)),
        ("2026-10-05", date(2026, 10, 5)),
        ("2026-10-05T10:00:00", date(2026, 10, 5)),
        ("31/02/2026", None),
        ("data", None),
        ("", None),
    ],
)
def test_parse_date(text: str, expected: date | None) -> None:
    assert parse_date(text) == expected


def test_parse_rows_skips_header_blank_and_garbage() -> None:
    rows = [
        ["data", "descricao", "categoria", "valor"],
        [],
        ["05/10/2026", "feira", "mercado", "R$ 50,00"],
        ["sem data", "x", "y", "10"],
        ["06/10/2026", "uber"],
        ["07/10/2026", "cinema", "lazer", "abc"],
    ]
    (only,) = parse_rows(rows, ("data", "descricao", "categoria", "valor"))
    assert (only.day, only.amount_cents, only.category, only.description) == (
        date(2026, 10, 5),
        5000,
        "mercado",
        "feira",
    )


def test_parse_rows_follows_configured_columns() -> None:
    (e,) = parse_rows([["12,5", "padaria", "2026-10-05"]], ("valor", "descricao", "data"))
    assert (e.amount_cents, e.description, e.category) == (1250, "padaria", "")


def test_tab_placeholders() -> None:
    assert tab_name("Gastos {month:02d}-{year}", 2026, 3) == "Gastos 03-2026"
    assert tab_name("Gastos", 2026, 3) == "Gastos"


async def test_append_request_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, fake = make(monkeypatch, "Gastos {month:02d}", ("data", "extra", "valor", "descricao"))
    await adapter.add_expense("k", 1250, "mercado", "feira", date(2026, 10, 5))
    token, append = fake.calls
    assert token[2]["data"]["grant_type"] == "refresh_token"
    method, url, kw = append
    assert method == "POST"
    assert url == (
        "https://sheets.googleapis.com/v4/spreadsheets/sheet1/values/"
        "%27Gastos%2010%27%21A%3AZ%3Aappend"
    )
    assert kw["params"]["valueInputOption"] == "USER_ENTERED"
    assert kw["headers"] == {"Authorization": "Bearer at"}
    assert kw["json"] == {"values": [["05/10/2026", "", 12.5, "feira"]]}


async def test_month_tab_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, fake = make(monkeypatch, "G{month:02d}")
    await adapter.add_expense("a", 100, "c", "d", date(2026, 10, 5))
    await adapter.add_expense("b", 200, "c", "d", date(2026, 11, 5))
    assert await adapter.month_total(2026, 11) == 200
    assert set(fake.tabs) == {"%27G10%27", "%27G11%27"}


async def test_token_refreshed_once(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, fake = make(monkeypatch)
    await adapter.month_total(2026, 10)
    await adapter.month_total(2026, 10)
    assert sum(1 for c in fake.calls if c[1].endswith("/token")) == 1


async def test_idempotency_survives_without_second_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, fake = make(monkeypatch)
    first = await adapter.add_expense("k", 100, "c", "d", date(2026, 10, 5))
    again = await adapter.add_expense("k", 100, "c", "d", date(2026, 10, 5))
    assert first == again
    assert sum(1 for c in fake.calls if c[0] == "POST" and "append" in c[1]) == 1


async def test_failed_append_can_be_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, fake = make(monkeypatch)
    fake.status = 500
    with pytest.raises(ExpensesError):
        await adapter.add_expense("k", 100, "c", "d", date(2026, 10, 5))
    fake.status = 200
    await adapter.add_expense("k", 100, "c", "d", date(2026, 10, 5))
    assert await adapter.month_total(2026, 10) == 100


async def test_old_keys_are_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ = make(monkeypatch)
    for i in range(205):
        await adapter.add_expense(f"k{i}", 1, "c", "d", date(2026, 10, 5))
    assert await adapter.month_total(2026, 10) == 205
    await adapter.add_expense("k0", 1, "c", "d", date(2026, 10, 5))
    assert await adapter.month_total(2026, 10) == 206


@pytest.mark.parametrize("status", [401, 403, 404, 500])
async def test_http_errors_are_wrapped(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    adapter, fake = make(monkeypatch)
    fake.status = status
    with pytest.raises(ExpensesError, match=str(status)):
        await adapter.month_total(2026, 10)


@pytest.mark.parametrize("exc", [aiohttp.ClientConnectionError(), TimeoutError()])
async def test_network_errors_are_wrapped(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    adapter, fake = make(monkeypatch)
    fake.fail = exc
    with pytest.raises(ExpensesError) as info:
        await adapter.add_expense("k", 100, "c", "d", date(2026, 10, 5))
    assert info.value.__cause__ is exc


async def test_token_failure_is_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ = make(monkeypatch)

    class Denied:
        def post(self, url: str, **kw: Any) -> FakeResponse:
            return FakeResponse(400)

    monkeypatch.setattr(adapter, "_http", Denied)
    with pytest.raises(ExpensesError, match="token"):
        await adapter.month_total(2026, 10)
