from __future__ import annotations

import asyncio
import re
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from app.application.tool import Tool
from app.application.tools.args import object_schema, opt_str, plain, str_arg
from app.domain.actions import Repeat, ScheduledAction, next_occurrence
from app.domain.exceptions import DomainError, ToolArgumentError
from app.domain.reminders import SAY_PREFIX, Reminder, ReminderKind
from app.domain.scenes import Scene, SceneStep
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from app.application.briefing import Briefing
    from app.ports.actions import ActionStorePort
    from app.ports.climate import ClimatePort
    from app.ports.light import LightPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.scenes import ScenesPort

BRIEFING_TOKEN = "{briefing}"  # noqa: S105 - a placeholder, not a secret
SAY_VALID_FOR = timedelta(hours=1)
PRE_SLEEP = timedelta(minutes=15)
WAKE_TEXT = "Bom dia! Daily em 30 minutos."
PRE_SLEEP_TEXT = "Hora de desacelerar: 15 minutos para dormir."
DAYS = {
    "weekdays": Repeat.WEEKDAYS,
    "dias uteis": Repeat.WEEKDAYS,
    "weekends": Repeat.WEEKENDS,
    "fim de semana": Repeat.WEEKENDS,
    "fins de semana": Repeat.WEEKENDS,
    "daily": Repeat.DAILY,
    "todo dia": Repeat.DAILY,
    "todos os dias": Repeat.DAILY,
}
TIME = re.compile(r"^(\d{1,2})(?::(\d{2}))?$")
MAX_HOUR, MAX_MINUTE = 23, 59


def parse_clock(raw: str) -> time:
    match = TIME.match(raw.strip())
    if match is None or int(match[1]) > MAX_HOUR or int(match[2] or 0) > MAX_MINUTE:
        raise ToolArgumentError("'time' deve ser HH:MM")
    return time(int(match[1]), int(match[2] or 0))


def parse_days(raw: str | None, default: Repeat) -> Repeat:
    if raw is None:
        return default
    repeat = DAYS.get(plain(raw).strip())
    if repeat is None:
        raise ToolArgumentError("'days': weekdays, weekends ou daily")
    return repeat


class Say(Tool):
    spec = ToolSpec(
        name="say",
        description="Fala um texto agora no dispositivo de voz. '{briefing}' fala o resumo do dia.",
        parameters=object_schema({"text": ("string", "O que falar, curto.")}),
        segment="agenda",
    )

    def __init__(
        self,
        store: ReminderStorePort,
        clock: Callable[[], datetime],
        briefing: Briefing | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._briefing = briefing

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        text = str_arg(args, "text")
        if text.strip() == BRIEFING_TOKEN:
            if self._briefing is None:
                raise ToolArgumentError("sem resumo do dia configurado")
            text = await self._briefing.compose()
        now = self._clock()
        reminder = Reminder(
            f"{SAY_PREFIX}{uuid4().hex[:8]}", text, now, ReminderKind.REMINDER, now + SAY_VALID_FOR
        )
        await self._store.put(reminder)
        return "falando"


class SetupRoutine(Tool):
    spec = ToolSpec(
        name="setup_routine",
        description=(
            "Configura a rotina de acordar ou dormir: cria as cenas e agenda. "
            "'me acorda às 9:30' ou 'quero dormir à 1h'. Refazer substitui a anterior."
        ),
        parameters=object_schema(
            {
                "kind": ("string", "acordar ou dormir."),
                "time": ("string", "Hora de acordar ou de dormir, HH:MM."),
                "days": ("string", "weekdays, weekends ou daily. Padrão: acordar dias úteis."),
            },
            required=["kind", "time"],
        ),
        segment="home",
    )

    def __init__(
        self,
        scenes: ScenesPort,
        actions: ActionStorePort,
        clock: Callable[[], datetime],
        light: LightPort,
        climate: ClimatePort,
    ) -> None:
        self._scenes = scenes
        self._actions = actions
        self._clock = clock
        self._light = light
        self._climate = climate

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        kind = plain(str_arg(args, "kind")).strip()
        at = parse_clock(str_arg(args, "time"))
        if kind == "acordar":
            await self._wake(at, parse_days(opt_str(args, "days"), Repeat.WEEKDAYS))
        elif kind == "dormir":
            await self._sleep(at, parse_days(opt_str(args, "days"), Repeat.DAILY))
        else:
            raise ToolArgumentError("'kind' deve ser acordar ou dormir")
        return f"rotina {kind} às {at:%H:%M}"

    async def _wake(self, at: time, repeat: Repeat) -> None:
        steps = (
            *await self._lights({"power": True, "brightness": 100, "color_temperature": 100}),
            *await self._climates({"power": False}),
            SceneStep("say", {"text": WAKE_TEXT}),
            SceneStep("say", {"text": BRIEFING_TOKEN}),
        )
        await self._scenes.put(Scene("acordar", steps))
        await self._schedule("acordar", at, repeat)

    async def _sleep(self, at: time, repeat: Repeat) -> None:
        warm = await self._lights({"power": True, "brightness": 20, "color_temperature": 0})
        pre = (*warm, SceneStep("say", {"text": PRE_SLEEP_TEXT}))
        off = (
            *await self._lights({"power": False}),
            SceneStep("control_music", {"paused": True}),
        )
        await self._scenes.put(Scene("pré-sono", pre))
        await self._scenes.put(Scene("dormir", off))
        before = (datetime.combine(self._clock().date(), at) - PRE_SLEEP).time()
        await self._schedule("pré-sono", before, repeat)
        await self._schedule("dormir", at, repeat)

    async def _lights(self, args: Mapping[str, object]) -> list[SceneStep]:
        # one step per lamp: without a name set_light fails once there is more than one
        return [SceneStep("set_light", {"name": n, **args}) for n in await _names(self._light)]

    async def _climates(self, args: Mapping[str, object]) -> list[SceneStep]:
        return [SceneStep("set_climate", {"name": n, **args}) for n in await _names(self._climate)]

    async def _schedule(self, scene: str, at: time, repeat: Repeat) -> None:
        now = self._clock()
        floor = datetime.combine(now.date(), at, tzinfo=now.tzinfo) - timedelta(days=1)
        first = next_occurrence(floor, repeat, now)
        if first is None:
            raise ToolArgumentError("repetição inválida")
        slug = plain(scene).replace(" ", "-")
        # fixed id: running setup again replaces the previous schedule of this scene
        await self._actions.put(
            ScheduledAction(
                f"rotina-{slug}", "run_scene", {"name": scene}, first, f"rotina {scene}", repeat
            )
        )


async def _names(port: LightPort | ClimatePort) -> tuple[str, ...]:
    try:
        return tuple(await asyncio.wait_for(port.devices(), 5.0))
    except (DomainError, TimeoutError):
        return ()  # an unreachable vendor must not block the rest of the routine
