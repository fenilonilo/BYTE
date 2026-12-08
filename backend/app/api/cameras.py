from __future__ import annotations

import json
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_token
from app.api.control import PANEL
from app.api.deps import get_camera_hub, get_camera_live, get_runner
from app.api.schemas import (
    CameraLiveSchema,
    CameraMessageSchema,
    CamerasSchema,
    LiveViewSchema,
    PtzSchema,
    WebRtcAnswerSchema,
    WebRtcOfferSchema,
)
from app.application.camera_hub import CameraHub
from app.application.camera_live import CameraLive
from app.application.tool_runner import ToolRunner
from app.domain.exceptions import (
    CameraUnavailableError,
    LiveVideoUnavailableError,
    UnknownCameraError,
)
from app.domain.tools import ToolCall

router = APIRouter(dependencies=[Depends(require_token)])

Hub = Annotated[CameraHub | None, Depends(get_camera_hub)]
Live = Annotated[CameraLive | None, Depends(get_camera_live)]
Runner = Annotated[ToolRunner, Depends(get_runner)]
DOWN = "camera indisponivel"


async def _run(runner: ToolRunner, tool: str, args: dict[str, object]) -> str:
    call = ToolCall(id=uuid4().hex, name=tool, arguments=json.dumps(args))
    return (await runner.run(call, PANEL, None)).output


def _known(names: tuple[str, ...], name: str) -> None:
    if name not in names:
        raise HTTPException(status.HTTP_404_NOT_FOUND)


@router.get("/cameras", response_model=CamerasSchema)
async def list_cameras(hub: Hub) -> CamerasSchema:
    return CamerasSchema(cameras=list(hub.names()) if hub else [])


@router.get("/cameras/live", response_model=CameraLiveSchema)
async def live_state(live: Live) -> CameraLiveSchema:
    view = live.current() if live else None
    if view is None:
        return CameraLiveSchema(live=None)
    return CameraLiveSchema(live=LiveViewSchema(camera=view.camera, quality=view.quality))


@router.delete("/cameras/live", status_code=status.HTTP_204_NO_CONTENT)
async def close_live(live: Live, runner: Runner) -> None:
    if live is not None:
        await _run(runner, "close_camera_live", {})


@router.get("/cameras/{name}/latest.jpg")
async def latest_frame(name: str, hub: Hub) -> Response:
    frame = hub.latest(name) if hub and name in hub.names() else None
    if frame is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return Response(content=frame.jpeg, media_type="image/jpeg")


@router.post("/cameras/{name}/webrtc", response_model=WebRtcAnswerSchema)
async def webrtc(name: str, body: WebRtcOfferSchema, live: Live) -> WebRtcAnswerSchema:
    if live is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    try:
        return WebRtcAnswerSchema(sdp=await live.answer(name, body.quality, body.sdp))
    except UnknownCameraError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    except (CameraUnavailableError, LiveVideoUnavailableError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, DOWN) from exc


async def _move(hub: CameraHub | None, name: str, pan: float, tilt: float, zoom: float) -> None:
    if hub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    _known(hub.names(), name)
    try:
        await hub.move(name, pan, tilt, zoom)
    except CameraUnavailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, DOWN) from exc


@router.post("/cameras/{name}/move", status_code=status.HTTP_204_NO_CONTENT)
async def move(name: str, body: PtzSchema, hub: Hub) -> None:
    await _move(hub, name, body.pan, body.tilt, body.zoom)


@router.post("/cameras/{name}/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop(name: str, hub: Hub) -> None:
    await _move(hub, name, 0.0, 0.0, 0.0)


@router.post("/cameras/{name}/snapshot", response_model=CameraMessageSchema)
async def snapshot(name: str, hub: Hub, runner: Runner) -> CameraMessageSchema:
    if hub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    _known(hub.names(), name)
    return CameraMessageSchema(message=await _run(runner, "camera_snapshot", {"camera": name}))
