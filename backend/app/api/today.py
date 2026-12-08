from __future__ import annotations

from collections.abc import Callable  # noqa: TC003 - FastAPI reads the annotation at runtime
from datetime import datetime  # noqa: TC003
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status

from app.api.auth import require_token
from app.api.deps import get_plans, get_routine_writer, get_today, get_wall_clock
from app.api.schemas import DayCardSchema, TaskStatusSchema, TodaySchema
from app.application.today import TodayTimeline  # noqa: TC001
from app.domain.exceptions import PlanError, RoutineSourceError
from app.domain.plans import go_card, run_session, spoken
from app.ports.plans import PlansPort  # noqa: TC001
from app.ports.routine_writer import RoutineWriterPort  # noqa: TC001

router = APIRouter(dependencies=[Depends(require_token)])

TaskId = Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{1,64}$")]


@router.get("/today", response_model=TodaySchema)
async def today(timeline: Annotated[TodayTimeline, Depends(get_today)]) -> TodaySchema:
    result = await timeline.read()
    return TodaySchema.model_validate(
        {"date": result.day, "items": result.items, "unavailable": result.unavailable}
    )


@router.post("/today/tasks/{task_id}/status", status_code=status.HTTP_204_NO_CONTENT)
async def set_task_status(
    task_id: TaskId,
    body: TaskStatusSchema,
    writer: Annotated[RoutineWriterPort | None, Depends(get_routine_writer)],
) -> None:
    if writer is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Notion não configurado")
    try:
        await writer.set_status(task_id, body.status)
    except RoutineSourceError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="Notion indisponível") from exc


@router.get("/today/card", response_model=DayCardSchema)
async def today_card(
    front: Annotated[Literal["go", "corrida"], Query()],
    plans: Annotated[PlansPort | None, Depends(get_plans)],
    clock: Annotated[Callable[[], datetime], Depends(get_wall_clock)],
) -> DayCardSchema:
    if plans is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Planos não configurados")
    day = clock().date()
    try:
        text = await plans.read(front)
    except PlanError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="Plano indisponível") from exc
    card = go_card(text, day) if front == "go" else run_session(text, day)
    if card is None:
        return DayCardSchema(front=front, text=f"Sem card de hoje ({day:%d/%m}).")
    return DayCardSchema(front=front, text=spoken(card, front))
