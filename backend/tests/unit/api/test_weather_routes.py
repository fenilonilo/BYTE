from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.in_memory_weather import FLORIPA, InMemoryWeather
from app.api import deps
from app.api.control import router
from app.api.errors import install_error_handlers
from app.api.live_slot import REPLACED_CLOSE_CODE, LiveSlot
from app.api.panel import router as panel_router
from app.application.pending_actions import PendingActionStore
from app.application.status import StatusHub
from app.application.tool_runner import ToolRunner
from app.application.tools.catalog import build_tool_registry
from app.application.weather_display import WeatherDisplay
from app.domain.exceptions import WeatherUnavailableError
from tests.fakes.clock import FakeClock, wall
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from app.domain.weather import Forecast, Place

pytestmark = pytest.mark.unit

P = "/api/v1"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
WS = P + "/ws/panel"
BEARER = ["bearer", TOKEN]


class DownWeather(InMemoryWeather):
    async def forecast(self, place: Place) -> Forecast:
        raise WeatherUnavailableError("open-meteo answered 503")


class NoGeocoding(InMemoryWeather):
    async def find_place(self, query: str) -> Place:
        raise WeatherUnavailableError("open-meteo unreachable")


class HomeDown(InMemoryWeather):
    async def forecast(self, place: Place) -> Forecast:
        if place.name == "Goiânia":
            raise WeatherUnavailableError("open-meteo answered 503")
        return await super().forecast(place)


def _provide(value: object) -> Callable[[], object]:
    return lambda: value


async def _no_focus() -> datetime | None:
    return None


class Env:
    def __init__(
        self, weather: InMemoryWeather | None = None, hub: object = None, live: object = None
    ) -> None:
        weather = weather or InMemoryWeather()
        self.display = WeatherDisplay(weather, "Goiânia, GO")
        self.status = StatusHub(_no_focus, wall, RecordingLogger())
        pending = PendingActionStore(FakeClock())
        registry = build_tool_registry(
            InMemoryLight(),
            InMemoryClimate(),
            InMemoryMusic(),
            InMemoryCalendar(),
            InMemoryExpenses(),
            weather=(weather, self.display),
        )
        runner = ToolRunner(registry, pending, RecordingLogger(), tool_timeout=10.0)
        app = FastAPI()
        app.include_router(router, prefix=P)
        app.include_router(panel_router, prefix=P)
        install_error_handlers(app)
        overrides: dict[Callable[..., object], object] = {
            deps.get_settings: make_settings(),
            deps.get_runner: runner,
            deps.get_pending: pending,
            deps.get_weather: weather,
            deps.get_weather_display: self.display,
            deps.get_panel_slot: LiveSlot(),
            deps.get_status_hub: self.status,
            deps.get_document_hub: hub,
            deps.get_lynus: None,  # the real one reads the machine's .env
            deps.get_camera_hub: None,
            deps.get_camera_live: live,
        }
        for dep, value in overrides.items():
            app.dependency_overrides[dep] = _provide(value)
        self.client = TestClient(app)

    def weather(self) -> dict[str, object]:
        res = self.client.get(P + "/weather", headers=AUTH)
        assert res.status_code == 200
        body: dict[str, object] = res.json()
        return body


def test_weather_home() -> None:
    body = Env().weather()
    assert body["is_home"] is True
    assert body["errors"] == []
    forecast = body["forecast"]
    assert isinstance(forecast, dict)
    assert forecast["place"]["label"] == "Goiânia, Goiás"  # pyright: ignore[reportUnknownMemberType]
    assert len(forecast["hours"]) == 24  # pyright: ignore[reportUnknownArgumentType]
    assert len(forecast["days"]) == 7  # pyright: ignore[reportUnknownArgumentType]
    assert body["home_now"] == forecast["current"]
    assert set(forecast["days"][0]) == {"day", "condition", "low", "high", "rain_chance"}  # pyright: ignore[reportUnknownArgumentType]


def test_hours_keep_the_place_offset() -> None:
    hours = Env().weather()["forecast"]["hours"]  # pyright: ignore[reportIndexIssue, reportOptionalSubscript, reportUnknownVariableType]
    assert hours[0]["time"].endswith("-03:00")  # pyright: ignore[reportUnknownMemberType]


def test_weather_after_show_weather() -> None:
    env = Env()
    asyncio.run(env.display.show(FLORIPA))
    body = env.weather()
    assert body["is_home"] is False
    assert body["forecast"]["place"]["name"] == "Florianópolis"  # pyright: ignore[reportIndexIssue, reportOptionalSubscript]
    assert body["home_now"] is not None


def test_home_place_is_always_named() -> None:
    env = Env()
    assert env.weather()["home"] == {
        "name": "Goiânia",
        "region": "Goiás",
        "country": "Brasil",
        "label": "Goiânia, Goiás",
    }
    asyncio.run(env.display.show(FLORIPA))
    assert env.weather()["home"]["name"] == "Goiânia"  # pyright: ignore[reportIndexIssue, reportOptionalSubscript]
    assert Env(NoGeocoding()).weather()["home"] is None


def test_delete_display_goes_home() -> None:
    env = Env()
    asyncio.run(env.display.show(FLORIPA))
    res = env.client.delete(P + "/weather/display", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["is_home"] is True


def test_forecast_failure_is_partial() -> None:
    body = Env(DownWeather()).weather()
    assert body["forecast"] is None
    assert body["home_now"] is None
    assert body["errors"] == ["forecast", "home"]


def test_home_failure_alone_keeps_the_other_city() -> None:
    env = Env(HomeDown())
    asyncio.run(env.display.show(FLORIPA))
    body = env.weather()
    assert body["forecast"] is not None
    assert body["home_now"] is None
    assert body["errors"] == ["home"]


def test_geocoding_down_blanks_both() -> None:
    body = Env(NoGeocoding()).weather()
    assert (body["forecast"], body["home_now"], body["errors"]) == (
        None,
        None,
        ["forecast", "home"],
    )


def test_weather_requires_token() -> None:
    env = Env()
    assert env.client.get(P + "/weather").status_code == 401
    assert env.client.delete(P + "/weather/display").status_code == 401


def test_panel_socket_rejects_bad_token() -> None:
    env = Env()
    with (
        pytest.raises(WebSocketDisconnect),
        env.client.websocket_connect(WS, subprotocols=["bearer", "x" * 40]) as ws,
    ):
        ws.receive_json()


def test_show_pushes_weather_message() -> None:
    env = Env()
    with env.client.websocket_connect(WS, subprotocols=BEARER) as ws:
        assert ws.receive_json()["type"] == "status"
        ws.portal.call(env.display.show, FLORIPA)
        assert ws.receive_json() == {"type": "weather"}


def test_delete_display_pushes() -> None:
    env = Env()
    with env.client.websocket_connect(WS, subprotocols=BEARER) as ws:
        assert ws.receive_json()["type"] == "status"
        env.client.delete(P + "/weather/display", headers=AUTH)
        assert ws.receive_json() == {"type": "weather"}


def test_second_panel_replaces_first() -> None:
    env = Env()
    with (
        env.client.websocket_connect(WS, subprotocols=BEARER) as first,
        env.client.websocket_connect(WS, subprotocols=BEARER) as second,
    ):
        assert first.receive_json()["type"] == "status"
        with pytest.raises(WebSocketDisconnect) as info:
            first.receive_json()
        assert info.value.code == REPLACED_CLOSE_CODE
        assert second.receive_json()["type"] == "status"
        second.portal.call(env.display.show, FLORIPA)
        assert second.receive_json() == {"type": "weather"}


def test_documents_change_pushes_to_panel() -> None:
    from app.adapters.memory.in_memory_documents import InMemoryDocuments  # noqa: PLC0415
    from app.application.document_hub import DocumentHub  # noqa: PLC0415
    from app.domain.documents import DocumentJob  # noqa: PLC0415
    from tests.unit.application.test_document_hub import NOW, Reminders  # noqa: PLC0415

    store = InMemoryDocuments()
    hub = DocumentHub(store, Reminders(), None, lambda: NOW)
    env = Env(hub=hub)
    with env.client.websocket_connect(WS, subprotocols=BEARER) as ws:
        assert ws.receive_json()["type"] == "status"
        ws.portal.call(store.submit, DocumentJob("0123456789ab", "t", "x", "", NOW))
        ws.portal.call(hub.tick)
        assert ws.receive_json() == {"type": "documents"}


def test_camera_live_change_pushes_to_panel() -> None:
    from app.application.camera_live import CameraLive  # noqa: PLC0415
    from tests.fakes.camera import FakeCameraPort  # noqa: PLC0415
    from tests.fakes.live_video import FakeLiveVideo  # noqa: PLC0415

    live = CameraLive(FakeCameraPort({"Portão": b""}, clock=wall), FakeLiveVideo(), wall)
    env = Env(live=live)
    with env.client.websocket_connect(WS, subprotocols=BEARER) as ws:
        assert ws.receive_json()["type"] == "status"
        ws.portal.call(live.open, "Portão")
        assert ws.receive_json() == {"type": "camera_live"}
    assert live._listeners == []  # pyright: ignore[reportPrivateUsage]


def test_status_for_screens_and_on_the_panel_socket() -> None:
    env = Env()
    idle = {"mood": "normal", "focus_until": None, "attention": None}
    res = env.client.get(P + "/status", headers=AUTH)
    assert (res.status_code, res.json()) == (200, idle)
    assert env.client.get(P + "/status").status_code == 401
    with env.client.websocket_connect(WS, subprotocols=BEARER) as ws:
        assert ws.receive_json() == {"type": "status"} | idle
