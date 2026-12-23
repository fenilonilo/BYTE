from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.api.auth import require_token
from app.api.deps import get_parcels
from app.api.schemas import (
    AttributionSchema,
    ParcelCreateSchema,
    ParcelSchema,
    ParcelSourceSchema,
    ParcelsSchema,
)
from app.application.parcels import ParcelService
from app.domain.exceptions import ParcelNotFoundError, ParcelTooSoonError, ToolArgumentError

router = APIRouter(dependencies=[Depends(require_token)])

ParcelId = Annotated[str, Path(min_length=1, max_length=64)]
Parcels = Annotated[ParcelService, Depends(get_parcels)]


async def _listed(service: ParcelService) -> ParcelsSchema:
    credit = service.attribution
    return ParcelsSchema(
        items=[ParcelSchema.model_validate(p) for p in await service.visible()],
        sources=[ParcelSourceSchema.model_validate(s) for s in service.sources()],
        attribution=None if credit is None else AttributionSchema.model_validate(credit),
    )


@router.get("/parcels", response_model=ParcelsSchema)
async def list_parcels(service: Parcels) -> ParcelsSchema:
    return await _listed(service)


@router.post("/parcels", response_model=ParcelSchema)
async def add_parcel(body: ParcelCreateSchema, service: Parcels) -> ParcelSchema:
    try:
        parcel = await service.track(body.value, body.label)
    except ToolArgumentError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    return ParcelSchema.model_validate(parcel)


@router.post("/parcels/refresh", response_model=ParcelsSchema)
async def refresh_parcels(service: Parcels) -> ParcelsSchema:
    try:
        await service.refresh_now()
    except ParcelTooSoonError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    return await _listed(service)


@router.delete("/parcels/{parcel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_parcel(parcel_id: ParcelId, service: Parcels) -> None:
    try:
        await service.forget(parcel_id)
    except ParcelNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Encomenda não encontrada") from exc
