from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_phone_location, get_settings, get_wall_clock
from app.api.phone import router
from app.application.phone_location import PhoneLocation
from app.domain.weather import PhoneFix, Place
from tests.fakes.world import TOKEN, make_settings

pytestmark = pytest.mark.unit

URL = "/api/v1/phone/location"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOON = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def client() -> tuple[TestClient, PhoneLocation]:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    phone = PhoneLocation()
    app.dependency_overrides[get_settings] = make_settings
    app.dependency_overrides[get_phone_location] = lambda: phone
    app.dependency_overrides[get_wall_clock] = lambda: lambda: NOON
    return TestClient(app), phone


def test_the_app_reports_where_the_phone_is() -> None:
    http, phone = client()
    body = {
        "latitude": -29.68,
        "longitude": -53.81,
        "name": "Santa Maria",
        "region": "Rio Grande do Sul",
        "country": "Brasil",
        "address": "R. do Acampamento, 10",
    }
    assert http.put(URL, json=body, headers=AUTH).status_code == 200
    place = Place("Santa Maria", "Rio Grande do Sul", "Brasil", -29.68, -53.81)
    assert phone.last == PhoneFix(place, "R. do Acampamento, 10", NOON)


def test_a_position_without_a_city_is_named_by_its_coordinates() -> None:
    http, phone = client()
    body = {"latitude": -29.6842, "longitude": -53.8069}
    assert http.put(URL, json=body, headers=AUTH).is_success
    assert phone.last is not None
    assert phone.last.place.name == "-29.684, -53.807"


@pytest.mark.parametrize(
    "body",
    [{"latitude": 91, "longitude": 0}, {"latitude": 0, "longitude": 181}, {"latitude": 0}],
)
def test_impossible_positions_are_refused(body: dict[str, float]) -> None:
    http, phone = client()
    assert http.put(URL, json=body, headers=AUTH).status_code == 422
    assert phone.last is None


def test_the_position_needs_the_token() -> None:
    http, _ = client()
    assert http.put(URL, json={"latitude": 0, "longitude": 0}).status_code == 401
