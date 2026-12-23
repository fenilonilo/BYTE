from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import HolidayError, ModelUnavailableError, WeatherUnavailableError
from app.ports.chat_model import ChatModelPort
from app.ports.holidays import HolidayPort
from app.ports.live_session import LiveSession, LiveSessionPort
from app.ports.weather import WeatherPort

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.holidays import Holiday
    from app.domain.model import ModelMessage, ModelTurn
    from app.domain.tools import ToolSpec
    from app.domain.weather import Forecast, Place


class UnavailableChatModel(ChatModelPort):
    """Stands in when the provider key is missing: the fast path still works, the model fails."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def complete(
        self, messages: Sequence[ModelMessage], tools: Sequence[ToolSpec]
    ) -> ModelTurn:
        raise ModelUnavailableError(self._reason)


class UnavailableLive(LiveSessionPort):
    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def open(self, instructions: str, tools: Sequence[ToolSpec]) -> LiveSession:
        raise ModelUnavailableError(self._reason)


class UnavailableWeather(WeatherPort):
    """Stands in when the weather extra is not installed."""

    async def find_place(self, query: str) -> Place:
        raise WeatherUnavailableError("weather extra not installed")

    async def forecast(self, place: Place) -> Forecast:
        raise WeatherUnavailableError("weather extra not installed")


class UnavailableHolidays(HolidayPort):
    """Stands in when aiohttp is not installed."""

    async def national(self, year: int) -> tuple[Holiday, ...]:
        raise HolidayError("holiday extra not installed")
