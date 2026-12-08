from __future__ import annotations

from datetime import date
from typing import Any

import aiohttp

from app.domain.exceptions import HealthUnavailableError
from app.domain.health import ExamHistory, ExamResult, Flag, find_exam
from app.ports.health import HealthPort

OK = 200
HTTP_TIMEOUT = 5.0


def _number(raw: object) -> float | None:
    return None if isinstance(raw, bool) or not isinstance(raw, int | float) else float(raw)


def _day(raw: object) -> date:
    return date.fromisoformat(str(raw)[:10])


def parse_analyte(raw: dict[str, Any]) -> ExamHistory | None:
    """One item of `GET /api/analitos`; the serie is [date, value] pairs, oldest first."""
    last = raw["ultimo"]
    value = _number(last["valor_num"])
    if value is None:
        return None
    day = _day(last["data"])
    latest = ExamResult(
        slug=str(raw["analito"]),
        name=str(raw["nome"]),
        value=value,
        unit=str(raw.get("unidade") or ""),
        ref_min=_number(raw.get("ref_min")),
        ref_max=_number(raw.get("ref_max")),
        day=day,
        flag=Flag(last["status"]),
    )
    earlier = [
        (_day(d), v)
        for d, p in raw.get("serie", [])
        if (v := _number(p)) is not None and _day(d) < day
    ]
    return ExamHistory(latest, earlier[-1] if earlier else None)


class SaudeHealth(HealthPort):
    """The Saúde app over HTTP Basic auth (any username, the password is its SAUDE_SENHA)."""

    def __init__(self, base_url: str, password: str, timeout: float = HTTP_TIMEOUT) -> None:
        self._url = f"{base_url.rstrip('/')}/api/analitos"
        self._headers = {"Authorization": aiohttp.encode_basic_auth("byte", password)}
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=self._timeout, headers=self._headers)
        return self._session

    async def _histories(self) -> list[ExamHistory]:
        try:
            async with self._http().get(self._url) as res:
                if res.status != OK:
                    raise HealthUnavailableError(f"saude {res.status}")
                body: list[dict[str, Any]] = await res.json()
            return [h for raw in body if (h := parse_analyte(raw))]
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as exc:
            raise HealthUnavailableError("saude unreachable or unreadable") from exc

    async def summary(self) -> tuple[ExamResult, ...]:
        return tuple(h.latest for h in await self._histories())

    async def exam(self, name: str) -> ExamHistory:
        return find_exam(name, await self._histories())

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()
