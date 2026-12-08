from __future__ import annotations

import asyncio

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.camera_hub import CameraHub
from app.application.camera_live import CameraLive
from app.application.tools.cameras import (
    CameraSnapshot,
    CloseCameraLive,
    MoveCamera,
    OpenCameraLive,
)
from app.application.tools.catalog import build_tool_registry
from app.domain.exceptions import ToolArgumentError
from tests.fakes.camera import FakeCameraPort
from tests.fakes.clock import wall
from tests.fakes.live_video import FakeLiveVideo


async def test_snapshot_tool_reports_panel_line() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    out = await CameraSnapshot(hub).execute({"camera": "garagem"}, key="garagem")
    assert out == "Snapshot de garagem no painel."
    assert hub.latest("garagem") is not None


async def test_unknown_camera_lists_names() -> None:
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=wall))
    out = await CameraSnapshot(hub).execute({"camera": "x"}, key="x")
    assert "garagem" in out


async def test_unavailable_camera_message() -> None:
    hub = CameraHub(FakeCameraPort({"quintal": b""}, down={"quintal"}, clock=wall))
    out = await CameraSnapshot(hub).execute({"camera": "quintal"}, key="quintal")
    assert out == "Câmera quintal indisponível agora."


def test_not_confirmation_gated() -> None:
    assert CameraSnapshot.spec.requires_confirmation is False


NAMES = {"Área do Fundo": b"\xff\xd8", "Portão": b"\xff\xd8", "quintal": b""}


def _world(
    video: FakeLiveVideo | None = None,
) -> tuple[FakeCameraPort, CameraHub, CameraLive]:
    port = FakeCameraPort(NAMES, down={"quintal"}, clock=wall)
    return port, CameraHub(port), CameraLive(port, video or FakeLiveVideo(), wall)


class _Sleep:
    def __init__(self, *, cancel: bool = False) -> None:
        self.calls: list[float] = []
        self._cancel = cancel

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        if self._cancel:
            raise asyncio.CancelledError


async def test_open_live_sets_view() -> None:
    _, _, live = _world()
    out = await OpenCameraLive(live).execute({"camera": "Portão"}, key="k")
    current = live.current()
    assert out == "Abrindo Portão ao vivo."
    assert current is not None and (current.camera, current.quality) == ("Portão", "auto")


async def test_open_live_with_quality() -> None:
    _, _, live = _world()
    await OpenCameraLive(live).execute({"camera": "Portão", "quality": "sd"}, key="k")
    current = live.current()
    assert current is not None and current.quality == "sd"


async def test_open_live_bad_quality_raises() -> None:
    _, _, live = _world()
    with pytest.raises(ToolArgumentError):
        await OpenCameraLive(live).execute({"camera": "Portão", "quality": "4k"}, key="k")


async def test_open_live_unknown_lists_names() -> None:
    _, _, live = _world()
    out = await OpenCameraLive(live).execute({"camera": "Garagem"}, key="k")
    assert out.startswith("Câmera desconhecida.") and "Portão" in out


async def test_close_live() -> None:
    _, _, live = _world()
    await live.open("Portão")
    assert await CloseCameraLive(live).execute({}, key="k") == "Câmera fechada."
    assert live.current() is None


async def test_move_stops_after_amount() -> None:
    port, hub, _ = _world()
    sleep = _Sleep()
    out = await MoveCamera(hub, sleep).execute(
        {"camera": "Portão", "direction": "direita", "amount": "muito"}, key="k"
    )
    assert out == "Portão movida para direita."
    assert sleep.calls == [1.5]
    assert port.moves == [("Portão", 0.5, 0.0, 0.0), ("Portão", 0.0, 0.0, 0.0)]


async def test_move_default_amount_is_short() -> None:
    _, hub, _ = _world()
    sleep = _Sleep()
    await MoveCamera(hub, sleep).execute({"camera": "Portão", "direction": "cima"}, key="k")
    assert sleep.calls == [0.5]


async def test_move_stops_even_if_sleep_cancelled() -> None:
    port, hub, _ = _world()
    with pytest.raises(asyncio.CancelledError):
        await MoveCamera(hub, _Sleep(cancel=True)).execute(
            {"camera": "Portão", "direction": "esquerda"}, key="k"
        )
    assert port.moves[-1] == ("Portão", 0.0, 0.0, 0.0)


async def test_move_unknown_direction_raises() -> None:
    _, hub, _ = _world()
    with pytest.raises(ToolArgumentError):
        await MoveCamera(hub, _Sleep()).execute({"camera": "Portão", "direction": "girar"}, key="k")


async def test_move_unknown_and_unavailable() -> None:
    _, hub, _ = _world()
    tool = MoveCamera(hub, _Sleep())
    assert "Portão" in await tool.execute({"camera": "x", "direction": "cima"}, key="k")
    out = await tool.execute({"camera": "quintal", "direction": "cima"}, key="k")
    assert out == "Câmera quintal indisponível agora."


def test_live_tools_not_confirmation_gated() -> None:
    for tool in (OpenCameraLive, CloseCameraLive, MoveCamera):
        assert tool.spec.requires_confirmation is False and tool.spec.segment == "cameras"


def test_catalog_registers_camera_tools() -> None:
    _, hub, live = _world()
    registry = build_tool_registry(
        InMemoryLight(),
        InMemoryClimate(),
        InMemoryMusic(),
        InMemoryCalendar(),
        InMemoryExpenses(),
        camera_hub=hub,
        camera_live=live,
    )
    names = {t.spec.name for t in registry.values()}
    assert {"camera_snapshot", "open_camera_live", "close_camera_live", "move_camera"} <= names


def test_catalog_without_live_has_no_live_tools() -> None:
    _, hub, _ = _world()
    registry = build_tool_registry(
        InMemoryLight(),
        InMemoryClimate(),
        InMemoryMusic(),
        InMemoryCalendar(),
        InMemoryExpenses(),
        camera_hub=hub,
    )
    names = {t.spec.name for t in registry.values()}
    assert "move_camera" in names and "open_camera_live" not in names
