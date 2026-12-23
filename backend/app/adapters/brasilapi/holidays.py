from __future__ import annotations

import json
from datetime import date
from typing import cast

import aiohttp

from app.domain.exceptions import HolidayError
from app.domain.holidays import Holiday
from app.ports.holidays import HolidayPort

URL = "https://brasilapi.com.br/api/feriados/v1/{year}"
TIMEOUT = 5.0
MAX_BYTES = 64_000  # a year is about 2 kB
MAX_NAME = 80
OK = 200


def _holiday(raw: object, year: int) -> Holiday | None:
    if not isinstance(raw, dict):
        return None
    item = cast("dict[str, object]", raw)
    day, name = item.get("date"), item.get("name")
    if not isinstance(day, str) or not isinstance(name, str) or not name.strip():
        return None
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return None
    return Holiday(parsed, name.strip()[:MAX_NAME]) if parsed.year == year else None


class BrasilApiHolidays(HolidayPort):
    """BrasilAPI national holidays: free, no key, no account."""

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT))
        return self._session

    async def _get(self, url: str) -> bytes:
        body = bytearray()
        try:
            async with self._http().get(url) as res:
                if res.status != OK:
                    raise HolidayError(f"brasilapi answered {res.status}")
                async for chunk in res.content.iter_chunked(8192):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise HolidayError("brasilapi answer too large")
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise HolidayError("brasilapi unreachable") from exc
        return bytes(body)

    async def national(self, year: int) -> tuple[Holiday, ...]:
        body = await self._get(URL.format(year=year))
        try:
            raw: object = json.loads(body)
        except ValueError as exc:
            raise HolidayError("unreadable holiday answer") from exc
        items = cast("list[object]", raw) if isinstance(raw, list) else []
        found = tuple(h for item in items if (h := _holiday(item, year)) is not None)
        if not found:
            raise HolidayError("no holiday in the answer")
        return found
