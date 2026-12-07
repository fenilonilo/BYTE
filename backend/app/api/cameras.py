from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_token
from app.api.deps import get_camera_hub
from app.api.schemas import CamerasSchema
from app.application.camera_hub import CameraHub

router = APIRouter(dependencies=[Depends(require_token)])

Hub = Annotated[CameraHub | None, Depends(get_camera_hub)]


@router.get("/cameras", response_model=CamerasSchema)
async def list_cameras(hub: Hub) -> CamerasSchema:
    return CamerasSchema(cameras=list(hub.names()) if hub else [])


@router.get("/cameras/{name}/latest.jpg")
async def latest_frame(name: str, hub: Hub) -> Response:
    frame = hub.latest(name) if hub and name in hub.names() else None
    if frame is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return Response(content=frame.jpeg, media_type="image/jpeg")
