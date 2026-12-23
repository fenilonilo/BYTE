from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.auth import accept_authorized
from app.api.deps import (
    get_camera_hub,
    get_camera_live,
    get_document_hub,
    get_lynus,
    get_panel_slot,
    get_settings,
    get_status_hub,
    get_weather_display,
)
from app.application.camera_hub import CameraListener
from app.application.camera_live import LiveListener
from app.application.document_hub import DocumentsListener
from app.application.lynus import LynusListener
from app.application.status import StatusListener
from app.application.weather_display import WeatherListener

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.api.live_slot import LiveSlot
    from app.application.camera_hub import CameraHub
    from app.application.camera_live import CameraLive
    from app.application.document_hub import DocumentHub
    from app.application.lynus import Lynus
    from app.application.status import StatusHub
    from app.application.weather_display import WeatherDisplay
    from app.config import Settings

router = APIRouter()


class PanelListener(WeatherListener):
    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def changed(self) -> None:
        # no data on purpose: the panel reads the truth from GET /weather
        with contextlib.suppress(Exception):
            await self._ws.send_json({"type": "weather"})


class PanelLynusListener(LynusListener):
    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def changed(self) -> None:
        # the panel reads the truth from GET /lynus
        with contextlib.suppress(Exception):
            await self._ws.send_json({"type": "lynus"})


class PanelDocumentsListener(DocumentsListener):
    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def changed(self) -> None:
        # the panel reads the truth from the documents routes
        with contextlib.suppress(Exception):
            await self._ws.send_json({"type": "documents"})


class PanelCameraListener(CameraListener):
    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def changed(self, name: str) -> None:
        # the panel reads the frame from GET /cameras/{name}/latest.jpg
        with contextlib.suppress(Exception):
            await self._ws.send_json({"type": "camera"})


class PanelLiveListener(LiveListener):
    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def live_changed(self) -> None:
        # the viewer reads GET /cameras/live and opens or closes its WebRTC link
        with contextlib.suppress(Exception):
            await self._ws.send_json({"type": "camera_live"})


class PanelStatusListener(StatusListener):
    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def status(self, payload: Mapping[str, str | None]) -> None:
        with contextlib.suppress(Exception):
            await self._ws.send_json({"type": "status", **payload})


@router.websocket("/ws/panel")
async def panel(
    websocket: WebSocket,
    *,
    settings: Settings = Depends(get_settings),
    slot: LiveSlot = Depends(get_panel_slot),
    display: WeatherDisplay = Depends(get_weather_display),
    lynus: Lynus | None = Depends(get_lynus),
    documents: DocumentHub | None = Depends(get_document_hub),
    cameras: CameraHub | None = Depends(get_camera_hub),
    camera_live: CameraLive | None = Depends(get_camera_live),
    status: StatusHub = Depends(get_status_hub),
) -> None:
    """Server -> panel pushes. One panel at a time; a new one replaces the old (4000)."""
    if not await accept_authorized(websocket, settings.api_token):
        return
    await slot.claim(websocket)
    listener = PanelListener(websocket)
    display.attach(listener)
    lynus_listener = PanelLynusListener(websocket)
    if lynus is not None:
        lynus.attach(lynus_listener)
    docs_listener = PanelDocumentsListener(websocket)
    if documents is not None:
        documents.attach(docs_listener)
    cam_listener = PanelCameraListener(websocket)
    if cameras is not None:
        cameras.attach(cam_listener)
    live_listener = PanelLiveListener(websocket)
    if camera_live is not None:
        camera_live.attach(live_listener)
    status_listener = PanelStatusListener(websocket)
    try:
        await status.send(status_listener)
        async for _ in websocket.iter_text():
            pass
    except WebSocketDisconnect:
        pass
    finally:
        display.detach(listener)
        status.detach(status_listener)
        if lynus is not None:
            lynus.detach(lynus_listener)
        if documents is not None:
            documents.detach(docs_listener)
        if cameras is not None:
            cameras.detach(cam_listener)
        if camera_live is not None:
            camera_live.detach(live_listener)
        slot.release(websocket)
