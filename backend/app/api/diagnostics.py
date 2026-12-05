from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.auth import require_token
from app.api.deps import get_diagnostics
from app.application.diagnostics import Diagnostics  # noqa: TC001 - FastAPI resolves it

router = APIRouter(dependencies=[Depends(require_token)])


class CheckSchema(BaseModel):
    key: str
    label: str
    area: str
    status: Literal["ok", "off", "degraded", "error"]
    reason: str
    hint: str


class DiagnosticsSchema(BaseModel):
    checked_at: datetime
    ok: bool
    items: list[CheckSchema]


@router.get("/diagnostics", response_model=DiagnosticsSchema)
async def diagnostics(
    service: Annotated[Diagnostics, Depends(get_diagnostics)],
    refresh: Annotated[int, Query(ge=0, le=1)] = 0,
) -> DiagnosticsSchema:
    report = await service.run(refresh=bool(refresh))
    return DiagnosticsSchema(
        checked_at=report.checked_at,
        ok=report.ok,
        items=[
            CheckSchema(
                key=c.key,
                label=c.label,
                area=c.area,
                status=c.status,
                reason=c.reason,
                hint=c.hint,
            )
            for c in report.checks
        ],
    )
