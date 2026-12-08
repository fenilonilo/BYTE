from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_weather import InMemoryWeather
from app.api import deps
from app.api.control import router
from app.application.briefing import Briefing
from app.application.weather_display import WeatherDisplay
from tests.fakes.clock import wall
from tests.fakes.world import TOKEN, make_settings
from tests.unit.application.test_briefing import MemReminders

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}


def client() -> TestClient:
    weather = InMemoryWeather()
    briefing = Briefing(
        weather,
        WeatherDisplay(weather, "Goiânia, GO"),
        InMemoryCalendar(),
        MemReminders(),
        None,
        wall,
    )
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_briefing] = lambda: briefing
    return TestClient(app)


def test_briefing_route_needs_the_token() -> None:
    assert client().get("/api/v1/briefing").status_code == 401


def test_briefing_route_returns_the_text() -> None:
    res = client().get("/api/v1/briefing", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["text"].startswith("Boa tarde. Hoje é quarta-feira, 21 de outubro.")
