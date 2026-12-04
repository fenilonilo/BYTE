from __future__ import annotations

import asyncio
import re
import time
import urllib.parse
from collections import OrderedDict
from datetime import date
from typing import Any

import aiohttp

from app.domain.exceptions import ExpensesError
from app.domain.world import Expense
from app.ports.expenses import ExpensesPort

API = "https://sheets.googleapis.com/v4/spreadsheets"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
OK = 200
REMEMBERED_KEYS = 200
KNOWN_COLUMNS = ("data", "descricao", "categoria", "valor")
_BR_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_THOUSANDS = re.compile(r"^\d{1,3}(\.\d{3})+$")


def parse_date(text: str) -> date | None:
    """`dd/mm/yyyy` or ISO `yyyy-mm-dd` (a time suffix is ignored); None when unreadable."""
    text = text.strip()
    try:
        if m := _BR_DATE.match(text):
            return date(int(m[3]), int(m[2]), int(m[1]))
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_amount_cents(text: str) -> int | None:
    """`R$ 1.234,56`, `1234.56`, `12,5` or `-` signs; None when unreadable."""
    clean = re.sub(r"[^\d,.\-]", "", text)
    if not clean or clean in {"-", ",", "."}:
        return None
    if "," in clean:
        clean = clean.replace(".", "").replace(",", ".")
    elif _THOUSANDS.match(clean.lstrip("-")):
        clean = clean.replace(".", "")
    try:
        value = float(clean)
    except ValueError:
        return None
    return round(value * 100)


def tab_name(template: str, year: int, month: int) -> str:
    return template.format(year=year, month=month)


def parse_rows(rows: list[list[str]], columns: tuple[str, ...]) -> tuple[Expense, ...]:
    """Expenses from sheet rows; header, blank and unreadable rows are skipped."""
    where = {name: i for i, name in enumerate(columns)}

    def cell(row: list[str], name: str) -> str:
        i = where.get(name)
        return str(row[i]) if i is not None and i < len(row) else ""

    found: list[Expense] = []
    for n, row in enumerate(rows, start=1):
        day = parse_date(cell(row, "data"))
        cents = parse_amount_cents(cell(row, "valor"))
        if day is None or cents is None:
            continue
        found.append(Expense(f"row{n}", cents, cell(row, "categoria"), cell(row, "descricao"), day))
    return tuple(found)


class GoogleSheetsExpenses(ExpensesPort):
    """Expenses in the owner's Google spreadsheet (Sheets API v4, scope spreadsheets).

    The amount is sent as a JSON number in reais, so it stays numeric whatever the sheet's locale.
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        sheet_id: str,
        *,
        tab: str = "Gastos",
        columns: tuple[str, ...] = KNOWN_COLUMNS,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._sheet = urllib.parse.quote(sheet_id, safe="")
        self._tab = tab
        self._columns = columns
        self._token = ""
        self._expires = 0.0
        self._session: aiohttp.ClientSession | None = None
        self._done: OrderedDict[str, Expense] = OrderedDict()
        self._lock = asyncio.Lock()

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        return self._session

    async def _access_token(self) -> str:
        if time.monotonic() < self._expires:
            return self._token
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        async with self._http().post(TOKEN_URL, data=data) as res:
            if res.status != OK:
                raise ExpensesError(f"google token refresh failed: {res.status}")
            body = await res.json()
        self._token = body["access_token"]
        self._expires = time.monotonic() + body["expires_in"] - 30
        return self._token

    def _range(self, year: int, month: int, suffix: str = "") -> str:
        tab = tab_name(self._tab, year, month).replace("'", "''")
        # the range is one encoded path segment; a method suffix (":append") must stay literal
        return f"/{self._sheet}/values/" + urllib.parse.quote(f"'{tab}'!A:Z", safe="") + suffix

    async def _call(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        body: object = None,
    ) -> dict[str, Any]:
        try:
            headers = {"Authorization": f"Bearer {await self._access_token()}"}
            async with self._http().request(
                method, API + path, params=params, json=body, headers=headers
            ) as res:
                data: dict[str, Any] = (
                    await res.json() if res.content_type == "application/json" else {}
                )
                status = res.status
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ExpensesError("google sheets unreachable") from exc
        if status >= 400:  # noqa: PLR2004
            raise ExpensesError(f"google sheets {status}")
        return data

    def _row(self, expense: Expense) -> list[str | float]:
        values: dict[str, str | float] = {
            "data": expense.day.strftime("%d/%m/%Y"),
            "descricao": expense.description,
            "categoria": expense.category,
            "valor": expense.amount_cents / 100,
        }
        return [values.get(name, "") for name in self._columns]

    async def add_expense(
        self, key: str, amount_cents: int, category: str, description: str, day: date
    ) -> Expense:
        async with self._lock:
            if key in self._done:
                return self._done[key]
            expense = Expense(key, amount_cents, category, description, day)
            await self._call(
                "POST",
                self._range(day.year, day.month, ":append"),
                {"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"},
                {"values": [self._row(expense)]},
            )
            self._done[key] = expense
            if len(self._done) > REMEMBERED_KEYS:
                self._done.popitem(last=False)
            return expense

    async def list_expenses(self, year: int, month: int) -> tuple[Expense, ...]:
        data = await self._call("GET", self._range(year, month))
        rows = parse_rows(data.get("values", []), self._columns)
        mine = (e for e in rows if (e.day.year, e.day.month) == (year, month))
        return tuple(sorted(mine, key=lambda e: e.day))

    async def month_total(self, year: int, month: int) -> int:
        return sum(e.amount_cents for e in await self.list_expenses(year, month))

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
