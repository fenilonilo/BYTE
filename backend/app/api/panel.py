from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.auth import accept_authorized
from app.api.deps import (
    get_document_hub,
    get_lynus,
    get_panel_slot,
    get_settings,
    get_weather_display,
)
from app.application.document_hub import DocumentsListener
from app.application.lynus import LynusListener
from app.application.weather_display import WeatherListener

if TYPE_CHECKING:
    from app.api.live_slot import LiveSlot
    from app.application.document_hub import DocumentHub
    from app.application.lynus import Lynus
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


@router.websocket("/ws/panel")
async def panel(
    websocket: WebSocket,
    *,
    settings: Settings = Depends(get_settings),
    slot: LiveSlot = Depends(get_panel_slot),
    display: WeatherDisplay = Depends(get_weather_display),
    lynus: Lynus | None = Depends(get_lynus),
    documents: DocumentHub | None = Depends(get_document_hub),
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
    try:
        async for _ in websocket.iter_text():
            pass
    except WebSocketDisconnect:
        pass
    finally:
        display.detach(listener)
        if lynus is not None:
            lynus.detach(lynus_listener)
        if documents is not None:
            documents.detach(docs_listener)
        slot.release(websocket)
