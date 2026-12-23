from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import (
    datetime_arg,
    int_arg,
    matches,
    object_schema,
    opt_enum,
    opt_str,
    str_arg,
)
from app.domain.actions import ACTION_TOOLS, REPEAT_WORDS, Repeat, ScheduledAction
from app.domain.exceptions import ActionNotFoundError, DomainError, ToolArgumentError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.ports.actions import ActionStorePort

MAX_MINUTES = 60 * 24 * 365


def describe(a: ScheduledAction, now: datetime) -> str:
    text = f"{a.at.astimezone(now.tzinfo):%d/%m %H:%M} {a.label}"
    return f"{text} ({REPEAT_WORDS[a.repeat]})" if a.repeat is not Repeat.NONE else text


def _parse_args(raw: str) -> Mapping[str, object]:
    try:
        parsed: object = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ToolArgumentError("'args' não é JSON válido") from exc
    if not isinstance(parsed, dict):
        raise ToolArgumentError("'args' deve ser um objeto JSON")
    return {str(k): v for k, v in parsed.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


class ScheduleAction(Tool):
    spec = ToolSpec(
        name="schedule_action",
        description=(
            "Agenda uma ação da casa para depois ou repetida: ex. desligar a luz em 30 minutos, "
            "ligar o ar às 18h, todo dia útil às 6h50. Informe 'at' OU 'in_minutes'."
        ),
        parameters=object_schema(
            {
                "tool": (
                    "string",
                    "set_light, set_climate, control_music, play_music ou run_scene.",
                ),
                "args": ("string", "Argumentos da ferramenta, como texto JSON."),
                "at": ("string", "Quando, ISO 8601."),
                "in_minutes": ("integer", "Daqui a quantos minutos."),
                "repeat": ("string", "none, daily, weekdays ou weekends. Padrão none."),
                "label": ("string", "Descrição curta, opcional."),
            },
            required=["tool", "args"],
        ),
        segment="home",
    )

    def __init__(
        self,
        store: ActionStorePort,
        lookup: Callable[[str], Tool],
        clock: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._lookup = lookup
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        now = self._clock()
        name = str_arg(args, "tool")
        inner = _parse_args(str_arg(args, "args"))
        self.check(name, inner)
        at = self._when(args, now)
        label = opt_str(args, "label") or self._label(name, inner)
        repeat = opt_enum(args, "repeat", Repeat) or Repeat.NONE
        action = ScheduledAction(
            hashlib.sha256(key.encode()).hexdigest()[:6], name, inner, at, label, repeat
        )
        await self._store.put(action)
        return f"agendado: {label} {at.astimezone(now.tzinfo):%d/%m %H:%M}"

    def check(self, name: str, inner: Mapping[str, object]) -> None:
        """Raises ToolArgumentError for what cannot be scheduled."""
        try:
            tool = self._lookup(name)
            forbidden = name not in ACTION_TOOLS or tool.needs_confirmation(inner)
        except DomainError:
            forbidden = True
        if forbidden:
            raise ToolArgumentError(f"ferramenta não agendável: {name}")

    def _when(self, args: Mapping[str, object], now: datetime) -> datetime:
        has_at, has_in = args.get("at") is not None, args.get("in_minutes") is not None
        if has_at == has_in:
            raise ToolArgumentError("informe só um: 'at' ou 'in_minutes'")
        if has_in:
            minutes = int_arg(args, "in_minutes")
            if not 0 < minutes <= MAX_MINUTES:
                raise ToolArgumentError("'in_minutes' fora do intervalo")
            return now + timedelta(minutes=minutes)
        at = datetime_arg(args, "at")
        if at.tzinfo is None:
            at = at.replace(tzinfo=now.tzinfo)
        if at <= now:
            raise ToolArgumentError("esse horário já passou")
        return at

    def _label(self, name: str, inner: Mapping[str, object]) -> str:
        tool = self._lookup(name)
        summary = tool.summarize(inner)
        if summary != name:
            return summary
        main = next((v for k in ("name", "action") if isinstance(v := inner.get(k), str)), "")
        return f"{name} {main}".strip()


class ListScheduledActions(Tool):
    spec = ToolSpec(
        name="list_scheduled_actions",
        description="Lista as ações da casa agendadas.",
        parameters=object_schema({}),
        segment="home",
    )

    def __init__(self, store: ActionStorePort, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        now = self._clock()
        return "; ".join(describe(a, now) for a in await self._store.all()) or "nenhuma ação"


class CancelScheduledAction(Tool):
    spec = ToolSpec(
        name="cancel_scheduled_action",
        description="Cancela uma ação agendada pela descrição.",
        parameters=object_schema(
            {"label": ("string", "Descrição como em list_scheduled_actions, ex.: luz da sala.")}
        ),
        segment="home",
    )

    def __init__(self, store: ActionStorePort, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        aid = opt_str(args, "id")  # the panel cancels the action it shows by id
        if aid is not None:
            await self._store.remove(aid)
            return f"{aid} cancelado"
        found = await self._find(str_arg(args, "label"))
        await self._store.remove(found.id)
        return f"cancelado: {found.label}"

    async def _find(self, label: str) -> ScheduledAction:
        hits = [a for a in await self._store.all() if matches(label, a.label)]
        if not hits:
            raise ActionNotFoundError("nenhuma ação com essa descrição")
        if len(hits) > 1:
            now = self._clock()
            options = "; ".join(describe(a, now) for a in hits)
            raise ToolArgumentError(f"mais de uma ação: {options}. Qual delas?")
        return hits[0]
