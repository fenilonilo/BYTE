from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import date_arg, object_schema, str_arg
from app.domain.exceptions import ToolArgumentError
from app.domain.plans import (
    FRONTS,
    go_card,
    replace_go_card,
    replace_run_session,
    run_session,
    spoken,
)
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import date, datetime

    from app.ports.plans import PlansPort

FRONT_HELP = "go (estudo de Go) ou corrida."


def _front(args: Mapping[str, object]) -> str:
    front = str_arg(args, "front").lower()
    if front not in FRONTS:
        raise ToolArgumentError(f"front deve ser: {', '.join(FRONTS)}")
    return front


def _day(args: Mapping[str, object], today: date) -> date:
    return today if args.get("date") is None else date_arg(args, "date")


class TodayCard(Tool):
    spec = ToolSpec(
        name="today_card",
        description="O card do dia do plano de Go ou de corrida: o que fazer e a versão mínima.",
        parameters=object_schema(
            {
                "front": ("string", FRONT_HELP),
                "date": ("string", "Dia YYYY-MM-DD; omita para hoje."),
            },
            required=["front"],
        ),
        segment="agenda",
    )

    def __init__(self, plans: PlansPort, clock: Callable[[], datetime]) -> None:
        self._plans = plans
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        front, day = _front(args), _day(args, self._clock().date())
        text = await self._plans.read(front)
        card = go_card(text, day) if front == "go" else run_session(text, day)
        if card is None:
            return f"sem {'card de Go' if front == 'go' else 'corrida'} em {day:%d/%m}"
        return spoken(card, front)


class UpdateCard(Tool):
    spec = ToolSpec(
        name="update_card",
        description=(
            "Troca o card de um dia do plano: o texto do dia (Go) ou o bloco da sessão "
            "(corrida). Edita o arquivo do dono; guarda cópia .bak."
        ),
        parameters=object_schema(
            {
                "front": ("string", FRONT_HELP),
                "date": ("string", "Dia YYYY-MM-DD do card."),
                "new_text": ("string", "Novo texto do card (Go) ou do bloco do dia (corrida)."),
            }
        ),
        segment="agenda",
        requires_confirmation=True,
    )

    def __init__(self, plans: PlansPort) -> None:
        self._plans = plans

    def summarize(self, args: Mapping[str, object]) -> str:
        return f"Alterar o card de {_front(args)} de {date_arg(args, 'date'):%d/%m}"

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        front, day, new = _front(args), date_arg(args, "date"), str_arg(args, "new_text")
        text = await self._plans.read(front)
        replace = replace_go_card if front == "go" else replace_run_session
        await self._plans.write(front, replace(text, day, new))
        return f"card de {front} de {day:%d/%m} atualizado"
