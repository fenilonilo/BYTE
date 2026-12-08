"""The Byte app: it registers for Firebase notices, fetches their text and reports its position."""

from __future__ import annotations

import datetime as dt  # noqa: TC003 - FastAPI resolves the annotation
from collections.abc import Callable  # noqa: TC003 - FastAPI resolves the annotation
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.adapters.firebase.firebase_push import FirebasePush
from app.api.auth import require_token
from app.api.deps import get_firebase, get_phone_location, get_wall_clock
from app.api.schemas import ActionSchema, NoticeSchema, PhoneLocationSchema, PhoneTokenSchema
from app.application.phone_location import PhoneLocation  # noqa: TC001 - FastAPI resolves it
from app.domain.weather import PhoneFix, Place

router = APIRouter(dependencies=[Depends(require_token)])

NoticeId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Firebase = Annotated[FirebasePush | None, Depends(get_firebase)]


def _on(firebase: FirebasePush | None) -> FirebasePush:
    if firebase is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "As notificações do app estão desligadas."
        )
    return firebase


@router.post("/phone/token")
async def register_phone(body: PhoneTokenSchema, firebase: Firebase) -> ActionSchema:
    _on(firebase).register(body.token)
    return ActionSchema(status="done", message="Celular registrado.")


@router.put("/phone/location")
async def phone_location(
    body: PhoneLocationSchema,
    phone: Annotated[PhoneLocation, Depends(get_phone_location)],
    clock: Annotated[Callable[[], dt.datetime], Depends(get_wall_clock)],
) -> ActionSchema:
    name = body.name or f"{body.latitude:.3f}, {body.longitude:.3f}"
    place = Place(name, body.region, body.country, body.latitude, body.longitude)
    phone.last = PhoneFix(place, body.address, clock())
    return ActionSchema(status="done", message="Localização recebida.")


@router.get("/phone/notices/{notice_id}")
async def phone_notice(notice_id: NoticeId, firebase: Firebase) -> NoticeSchema:
    notice = _on(firebase).notice(notice_id)
    if notice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aviso não encontrado.")
    return NoticeSchema(
        id=notice.id,
        title=notice.title,
        body=notice.body,
        priority=notice.priority,
        link=notice.link,
    )
