from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections.abc import Awaitable, Callable  # noqa: TC003 - FastAPI resolves the annotation
from typing import TYPE_CHECKING, Annotated
from uuid import uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    status,
)

from app.api.auth import require_token
from app.api.deps import (
    get_action_store,
    get_attention,
    get_briefing,
    get_calendar,
    get_climate,
    get_diary,
    get_expenses,
    get_health,
    get_host_status,
    get_known_uris,
    get_light,
    get_lists,
    get_memory_store,
    get_music,
    get_owner_filter,
    get_pending,
    get_presence,
    get_reminder_hub,
    get_reminder_store,
    get_runner,
    get_scenes,
    get_server_speaker,
    get_settings,
    get_status_hub,
    get_wall_clock,
    get_weather,
    get_weather_display,
    get_weekly_report,
)
from app.api.schemas import (
    ActionSchema,
    BillSchema,
    BillsSchema,
    BriefingSchema,
    CardSchema,
    CardsSchema,
    ClimatePatchSchema,
    ClimateSchema,
    ClimatesSchema,
    ColorSchema,
    ConfirmSchema,
    DiarySchema,
    EventCreateSchema,
    EventsSchema,
    ExamAlertSchema,
    ExamAlertsSchema,
    ExpenseCreateSchema,
    ExpenseSchema,
    ExpensesSchema,
    FinanceSummarySchema,
    LightPatchSchema,
    LightSchema,
    LightsSchema,
    ListItemsCreateSchema,
    ListsSchema,
    MemoriesSchema,
    MusicControlSchema,
    MusicDeviceSelectSchema,
    MusicDevicesSchema,
    MusicItemsSchema,
    MusicPlaySchema,
    MusicSchema,
    OwnerOnlyRequestSchema,
    OwnerOnlySchema,
    PendingConfirmationSchema,
    PlaceSchema,
    PresenceReportSchema,
    PresenceSchema,
    ReminderCreateSchema,
    RemindersSchema,
    ScenesSchema,
    ScheduledActionsSchema,
    ServerSchema,
    SpeakerSchema,
    SpeakerVolumeSchema,
    StateSchema,
    StatusSchema,
    VoiceMessageSchema,
    WeatherForecastSchema,
    WeatherSchema,
)
from app.application.briefing import Briefing  # noqa: TC001
from app.application.owner_filter import OwnerFilter, OwnerOutcome, outcome_text
from app.application.pending_actions import NOTHING_PENDING, PendingActionStore
from app.application.presence import Presence
from app.application.reminder_hub import ReminderHub  # noqa: TC001
from app.application.server_speaker import ServerSpeaker
from app.application.server_status import server_report
from app.application.status import Attention, StatusHub
from app.application.tool_runner import CONFIRM_ACTION, UNKNOWN_STATE, ToolRunner
from app.application.tools.lists import resolve_list

# FastAPI resolves these annotations at runtime, so they are real imports.
from app.application.tools.music import KnownUris  # noqa: TC001
from app.application.voice_message import MAX_BYTES, MIN_BYTES
from app.application.weather_display import WeatherDisplay
from app.application.weekly_report import WeeklyReport  # noqa: TC001
from app.config import Settings  # noqa: TC001
from app.domain.climate import ClimateMode, FanSpeed
from app.domain.exceptions import (
    DiaryNotFoundError,
    DomainError,
    EventNotFoundError,
    MemoryNotFoundError,
    MusicOfflineError,
    ToolArgumentError,
    UnknownMusicDeviceError,
)
from app.domain.light import LightMode
from app.domain.music import MediaKind
from app.domain.tools import ToolCall
from app.ports.actions import ActionStorePort  # noqa: TC001
from app.ports.calendar import CalendarPort  # noqa: TC001
from app.ports.climate import ClimatePort  # noqa: TC001
from app.ports.diary import DiaryPort
from app.ports.expenses import ExpensesPort
from app.ports.health import HealthPort  # noqa: TC001
from app.ports.host_status import HostStatusPort  # noqa: TC001
from app.ports.light import LightPort  # noqa: TC001
from app.ports.lists import TaskListsPort  # noqa: TC001
from app.ports.memory import MemoryStorePort  # noqa: TC001
from app.ports.music import MusicPort  # noqa: TC001
from app.ports.reminders import ReminderStorePort  # noqa: TC001
from app.ports.scenes import ScenesPort  # noqa: TC001
from app.ports.weather import WeatherPort

if TYPE_CHECKING:
    from pydantic import BaseModel

    from app.domain.weather import Forecast, Place

# One owner, one panel: all direct-control actions share one conversation, so there is one
# pending action at a time and it can never be confirmed from chat or live.
PANEL = "panel"
MAX_DIARY_ENTRIES = 200
ERROR_PREFIX = "erro: "
INTERNAL_FAILURE = "erro: falha interna na ferramenta"

router = APIRouter(dependencies=[Depends(require_token)])

Name = Annotated[str, Path(min_length=1, max_length=64)]
Runner = Annotated[ToolRunner, Depends(get_runner)]
Pending = Annotated[PendingActionStore, Depends(get_pending)]
Weather = Annotated[WeatherPort, Depends(get_weather)]
Display = Annotated[WeatherDisplay, Depends(get_weather_display)]
Screens = Annotated[StatusHub, Depends(get_status_hub)]
Diary = Annotated[DiaryPort, Depends(get_diary)]


async def _run(runner: ToolRunner, tool: str, args: dict[str, object]) -> str:
    call = ToolCall(id=uuid4().hex, name=tool, arguments=json.dumps(args))
    return (await runner.run(call, PANEL, None)).output


def _action(
    output: str, pending: PendingActionStore, *, conflict: str | None = None
) -> ActionSchema:
    if output.startswith("needs_confirmation"):
        action = pending.peek(PANEL)
        summary = "" if action is None else action.summary
        return ActionSchema(
            status="pending_confirmation",
            pending_confirmation=PendingConfirmationSchema(summary=summary),
        )
    if output.startswith(UNKNOWN_STATE):
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, detail=output)
    if output == INTERNAL_FAILURE:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal error")
    if output.startswith(ERROR_PREFIX):
        code = status.HTTP_409_CONFLICT if output == conflict else 422
        raise HTTPException(code, detail=output.removeprefix(ERROR_PREFIX))
    return ActionSchema(status="done", message=output)


async def _act(
    runner: ToolRunner, pending: PendingActionStore, tool: str, args: dict[str, object]
) -> ActionSchema:
    pending.drop(PANEL)  # any new request supersedes an unconfirmed one
    return _action(await _run(runner, tool, args), pending)


def _args(body: BaseModel, **extra: object) -> dict[str, object]:
    return {**body.model_dump(mode="json", exclude_none=True), **extra}


async def _light(light: LightPort, name: str) -> LightSchema:
    try:
        return LightSchema.model_validate(await light.get_state(name)).model_copy(
            update={"name": name}
        )
    except DomainError:
        # An unreachable lamp (owner away, unplugged) still shows, greyed out.
        return LightSchema(
            name=name,
            available=False,
            power=False,
            mode=LightMode.WHITE,
            brightness=0,
            color_temperature=0,
            color=ColorSchema(hue=0, saturation=0, brightness=0),
            timer_seconds=0,
            do_not_disturb=False,
        )


async def _climate(climate: ClimatePort, name: str) -> ClimateSchema:
    try:
        return ClimateSchema.model_validate(await climate.get_state(name)).model_copy(
            update={"name": name}
        )
    except DomainError:
        return ClimateSchema(
            name=name,
            available=False,
            power=False,
            mode=ClimateMode.COOL,
            target_temperature=0,
            current_temperature=0,
            fan_speed=FanSpeed.AUTO,
            swing=False,
            power_save=False,
            display_light=False,
            has_error=False,
        )


async def _lights(light: LightPort) -> list[LightSchema]:
    return list(await asyncio.gather(*(_light(light, n) for n in await light.devices())))


async def _climates(climate: ClimatePort) -> list[ClimateSchema]:
    return list(await asyncio.gather(*(_climate(climate, n) for n in await climate.devices())))


async def _music_state(music: MusicPort) -> MusicSchema:
    return MusicSchema.model_validate(await music.state())


@router.get("/state", response_model=StateSchema)
async def state(
    light: Annotated[LightPort, Depends(get_light)],
    climate: Annotated[ClimatePort, Depends(get_climate)],
    music: Annotated[MusicPort, Depends(get_music)],
    pending: Pending,
) -> StateSchema:
    # A dead vendor must not blank the whole panel: each section fails on its own, and they
    # run together so an offline lamp's timeout is not added to the others'.
    got_lights, got_climates, got_music = await asyncio.gather(
        _lights(light), _climates(climate), _music_state(music), return_exceptions=True
    )
    results = {"lights": got_lights, "climates": got_climates, "music": got_music}
    for result in results.values():
        if isinstance(result, BaseException) and not isinstance(result, DomainError):
            raise result
    errors = [name for name, result in results.items() if isinstance(result, DomainError)]
    lights = None if isinstance(got_lights, BaseException) else got_lights
    climates = None if isinstance(got_climates, BaseException) else got_climates
    playback = None if isinstance(got_music, BaseException) else got_music
    waiting = pending.peek(PANEL)
    return StateSchema(
        lights=lights,
        climates=climates,
        music=playback,
        pending_confirmation=(
            None if waiting is None else PendingConfirmationSchema(summary=waiting.summary)
        ),
        errors=errors,
    )


@router.get("/lights", response_model=LightsSchema)
async def list_lights(light: Annotated[LightPort, Depends(get_light)]) -> LightsSchema:
    return LightsSchema(lights=await _lights(light))


@router.patch("/lights/{name}", response_model=ActionSchema)
async def set_light(
    name: Name, body: LightPatchSchema, runner: Runner, pending: Pending
) -> ActionSchema:
    return await _act(runner, pending, "set_light", _args(body, name=name))


@router.get("/climate", response_model=ClimatesSchema)
async def list_climates(climate: Annotated[ClimatePort, Depends(get_climate)]) -> ClimatesSchema:
    return ClimatesSchema(climates=await _climates(climate))


@router.patch("/climate/{name}", response_model=ActionSchema)
async def set_climate(
    name: Name, body: ClimatePatchSchema, runner: Runner, pending: Pending
) -> ActionSchema:
    return await _act(runner, pending, "set_climate", _args(body, name=name))


@router.get("/music/state", response_model=MusicSchema)
async def music_state(music: Annotated[MusicPort, Depends(get_music)]) -> MusicSchema:
    return await _music_state(music)


@router.get("/music/devices", response_model=MusicDevicesSchema)
async def music_devices(
    music: Annotated[MusicPort, Depends(get_music)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MusicDevicesSchema:
    return MusicDevicesSchema.model_validate(
        {"devices": await music.list_devices(), "default": settings.spotify_device or None}
    )


@router.post("/music/device", response_model=ActionSchema)
async def select_music_device(
    body: MusicDeviceSelectSchema,
    music: Annotated[MusicPort, Depends(get_music)],
    pending: Pending,
) -> ActionSchema:
    pending.drop(PANEL)
    try:
        await music.select_device(body.name)
    except UnknownMusicDeviceError as exc:
        raise HTTPException(422, detail=f"Aparelho desconhecido: {body.name}") from exc
    except MusicOfflineError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    return ActionSchema(status="done", message=f"Reprodução movida para {body.name}")


@router.get("/music/search", response_model=MusicItemsSchema)
async def search_music(
    music: Annotated[MusicPort, Depends(get_music)],
    known: Annotated[KnownUris, Depends(get_known_uris)],
    q: Annotated[str, Query(min_length=1, max_length=200)],
    kind: MediaKind = MediaKind.TRACK,
) -> MusicItemsSchema:
    items = await music.search(q, kind)
    known.remember(items)  # only uris a search/playlist returned can be played
    return MusicItemsSchema.model_validate({"items": items})


@router.get("/music/playlists", response_model=MusicItemsSchema)
async def list_playlists(
    music: Annotated[MusicPort, Depends(get_music)],
    known: Annotated[KnownUris, Depends(get_known_uris)],
) -> MusicItemsSchema:
    items = await music.playlists()
    known.remember(items)
    return MusicItemsSchema.model_validate({"items": items})


@router.post("/music/play", response_model=ActionSchema)
async def play_music(body: MusicPlaySchema, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "play_music", _args(body))


@router.post("/music/control", response_model=ActionSchema)
async def control_music(body: MusicControlSchema, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "control_music", _args(body))


@router.get("/agenda", response_model=EventsSchema)
async def list_events(
    calendar: Annotated[CalendarPort, Depends(get_calendar)], date: dt.date
) -> EventsSchema:
    return EventsSchema.model_validate({"events": await calendar.list_events(date)})


@router.post("/agenda", response_model=ActionSchema)
async def create_event(body: EventCreateSchema, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "create_event", _args(body))


@router.delete("/agenda/{event_id}", response_model=ActionSchema)
async def delete_event(
    event_id: Name,
    runner: Runner,
    pending: Pending,
    calendar: Annotated[CalendarPort, Depends(get_calendar)],
) -> ActionSchema:
    try:
        event = await calendar.get_event(event_id)
    except EventNotFoundError as exc:
        pending.drop(PANEL)
        raise HTTPException(422, detail=str(exc)) from exc
    return await _act(runner, pending, "delete_event", {"event_id": event_id, "title": event.title})


@router.get("/finance/expenses", response_model=ExpensesSchema)
async def list_expenses(
    expenses: Annotated[ExpensesPort, Depends(get_expenses)],
    year: Annotated[int, Query(ge=2000, le=2100)],
    month: Annotated[int, Query(ge=1, le=12)],
) -> ExpensesSchema:
    rows = await expenses.list_expenses(year, month)
    return ExpensesSchema(
        expenses=[
            ExpenseSchema(
                amount_cents=e.amount_cents,
                category=e.category,
                description=e.description,
                date=e.day,
            )
            for e in rows
        ],
        total_cents=await expenses.month_total(year, month),
    )


@router.post("/finance/expenses", response_model=ActionSchema)
async def add_expense(body: ExpenseCreateSchema, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "add_expense", _args(body))


Expenses = Annotated[ExpensesPort, Depends(get_expenses)]
Year = Annotated[int, Query(ge=2000, le=2100)]
Month = Annotated[int, Query(ge=1, le=12)]


async def _finance[T](work: Awaitable[T]) -> T:
    try:
        return await work
    except DomainError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="Finanças indisponíveis") from exc


@router.get("/finance/summary", response_model=FinanceSummarySchema)
async def finance_summary(expenses: Expenses, year: Year, month: Month) -> FinanceSummarySchema:
    found = await _finance(expenses.summary(year, month))
    return FinanceSummarySchema.model_validate(found, from_attributes=True)


@router.get("/finance/bills", response_model=BillsSchema)
async def finance_bills(expenses: Expenses, year: Year, month: Month) -> BillsSchema:
    found = await _finance(expenses.bills(year, month))
    return BillsSchema(bills=[BillSchema.model_validate(b, from_attributes=True) for b in found])


@router.post("/finance/bills/{bill_id}/pay", response_model=ActionSchema)
async def pay_bill(
    bill_id: Name,
    runner: Runner,
    pending: Pending,
    expenses: Expenses,
    clock: Annotated[Callable[[], dt.datetime], Depends(get_wall_clock)],
) -> ActionSchema:
    today = clock().date()
    unpaid = await _finance(expenses.bills(today.year, today.month))
    bill = next((b for b in unpaid if b.id == bill_id), None)
    if bill is None:
        pending.drop(PANEL)
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Conta não está pendente")
    args: dict[str, object] = {"bill_id": bill.id, "description": bill.description}
    return await _act(runner, pending, "pay_bill", args)


@router.get("/finance/cards", response_model=CardsSchema)
async def finance_cards(expenses: Expenses, year: Year, month: Month) -> CardsSchema:
    found = await _finance(expenses.cards(year, month))
    return CardsSchema(cards=[CardSchema.model_validate(c, from_attributes=True) for c in found])


@router.get("/health-exams/alerts", response_model=ExamAlertsSchema)
async def exam_alerts(
    health: Annotated[HealthPort | None, Depends(get_health)],
) -> ExamAlertsSchema:
    if health is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Saúde não configurada")
    try:
        results = await health.summary()
    except DomainError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="Saúde indisponível") from exc
    return ExamAlertsSchema(
        items=[
            ExamAlertSchema(
                name=r.name,
                value=r.value,
                unit=r.unit,
                ref_min=r.ref_min,
                ref_max=r.ref_max,
                day=r.day,
                flag=r.flag.value,
            )
            for r in results
            if r.out_of_range
        ]
    )


@router.get("/status", response_model=StatusSchema)
async def screen_status(hub: Screens) -> StatusSchema:
    return StatusSchema.model_validate((await hub.current()).payload())


@router.post("/status/attention/clear", response_model=StatusSchema)
async def clear_attention(
    hub: Screens, attention: Annotated[Attention, Depends(get_attention)]
) -> StatusSchema:
    attention.clear()
    return StatusSchema.model_validate((await hub.current()).payload())


@router.get("/reminders", response_model=RemindersSchema)
async def list_reminders(
    store: Annotated[ReminderStorePort, Depends(get_reminder_store)],
) -> RemindersSchema:
    # calendar warnings and the briefing are derived by code; the panel shows the agenda
    reminders = [r for r in await store.all() if r.is_owned]
    return RemindersSchema.model_validate({"reminders": reminders})


@router.post("/reminders", response_model=ActionSchema)
async def create_reminder(
    body: ReminderCreateSchema, runner: Runner, pending: Pending
) -> ActionSchema:
    return await _act(runner, pending, "create_reminder", _args(body))


@router.delete("/reminders/{reminder_id}", response_model=ActionSchema)
async def cancel_reminder(reminder_id: Name, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "cancel_reminder", {"id": reminder_id})


@router.get("/actions", response_model=ScheduledActionsSchema)
async def list_actions(
    store: Annotated[ActionStorePort, Depends(get_action_store)],
) -> ScheduledActionsSchema:
    return ScheduledActionsSchema.model_validate({"actions": await store.all()})


@router.delete("/actions/{action_id}", response_model=ActionSchema)
async def cancel_action(action_id: Name, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "cancel_scheduled_action", {"id": action_id})


@router.get("/weekly-report", response_model=BriefingSchema)
async def weekly_report(
    report: Annotated[WeeklyReport, Depends(get_weekly_report)],
) -> BriefingSchema:
    return BriefingSchema(text=await report.compose())


@router.get("/briefing", response_model=BriefingSchema)
async def daily_briefing(
    briefing: Annotated[Briefing, Depends(get_briefing)],
) -> BriefingSchema:
    return BriefingSchema(text=await briefing.compose())


@router.get("/server", response_model=ServerSchema)
async def server_status(
    port: Annotated[HostStatusPort | None, Depends(get_host_status)],
    clock: Annotated[Callable[[], dt.datetime], Depends(get_wall_clock)],
) -> ServerSchema:
    if port is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Server status is not configured")
    report = await server_report(port, clock())
    return ServerSchema(ok=report.ok, summary=report.summary, problems=list(report.problems))


Speaker = Annotated[ServerSpeaker, Depends(get_server_speaker)]


@router.get("/speaker", response_model=SpeakerSchema)
async def speaker_volume(speaker: Speaker) -> SpeakerSchema:
    return SpeakerSchema(linked=speaker.linked, volume=speaker.volume)


async def _recording(request: Request) -> bytes:
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="Áudio passa de 30 s")
    if len(audio) < MIN_BYTES or len(audio) % 2:
        raise HTTPException(422, detail="Áudio deve ser PCM16 mono 24 kHz, de 0,3 a 30 s")
    return bytes(audio)


@router.post(
    "/speaker/message",
    response_model=VoiceMessageSchema,
    status_code=status.HTTP_202_ACCEPTED,
)
async def voice_message(
    request: Request,
    hub: Annotated[ReminderHub, Depends(get_reminder_hub)],
    clock: Annotated[Callable[[], dt.datetime], Depends(get_wall_clock)],
    now: bool = False,
) -> VoiceMessageSchema:
    if not hub.linked:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Nenhum alto-falante conectado"
        )
    rid = hub.voice.add(await _recording(request), at=clock(), urgent=now)
    if rid is None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, detail="Muitos recados na fila; espere tocar"
        )
    return VoiceMessageSchema(id=rid)


@router.post("/speaker", response_model=ActionSchema)
async def set_speaker_volume(body: SpeakerVolumeSchema, speaker: Speaker) -> ActionSchema:
    if not await speaker.set(body.volume):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "O cliente de voz do servidor está desligado."
        )
    return ActionSchema(status="done", message=f"Volume do servidor em {body.volume}%.")


PresenceDep = Annotated[Presence, Depends(get_presence)]


@router.get("/presence", response_model=PresenceSchema)
async def presence_now(presence: PresenceDep) -> PresenceSchema:
    state, since = await presence.current() or ("unknown", None)
    return PresenceSchema(state=state, since=since)


@router.post("/presence", status_code=status.HTTP_204_NO_CONTENT)
async def report_presence(
    body: PresenceReportSchema, presence: PresenceDep, background: BackgroundTasks
) -> None:
    if await presence.report(body.state):
        background.add_task(presence.announce, body.state == "home")


Owner = Annotated[OwnerFilter, Depends(get_owner_filter)]
_OWNER_FAILURES = {
    OwnerOutcome.OFFLINE: status.HTTP_503_SERVICE_UNAVAILABLE,
    OwnerOutcome.NOT_TRAINED: status.HTTP_409_CONFLICT,
    OwnerOutcome.UNKNOWN: status.HTTP_504_GATEWAY_TIMEOUT,
}


@router.get("/voice/owner-only", response_model=OwnerOnlySchema)
async def owner_only(owner: Owner) -> OwnerOnlySchema:
    return OwnerOnlySchema(linked=owner.linked, on=owner.on, ready=owner.ready)


@router.post("/voice/owner-only", response_model=ActionSchema)
async def set_owner_only(body: OwnerOnlyRequestSchema, owner: Owner) -> ActionSchema:
    outcome = await owner.set(body.on)
    if outcome in _OWNER_FAILURES:
        raise HTTPException(_OWNER_FAILURES[outcome], outcome_text(outcome, body.on))
    return ActionSchema(status="done", message=outcome_text(outcome, body.on))


@router.get("/lists", response_model=ListsSchema)
async def list_lists(lists: Annotated[TaskListsPort, Depends(get_lists)]) -> ListsSchema:
    titles = await lists.lists()
    rows = await asyncio.gather(*(lists.items(t) for t in titles))
    return ListsSchema.model_validate(
        {"lists": [{"title": t, "items": items} for t, items in zip(titles, rows, strict=True)]}
    )


@router.post("/lists/{title}/items", response_model=ActionSchema)
async def add_list_items(
    title: Name, body: ListItemsCreateSchema, runner: Runner, pending: Pending
) -> ActionSchema:
    return await _act(runner, pending, "add_to_list", {"list": title, "items": body.items})


@router.post("/lists/{title}/items/{item_id}/done", response_model=ActionSchema)
async def check_list_item(
    title: Name, item_id: str, lists: Annotated[TaskListsPort, Depends(get_lists)]
) -> ActionSchema:
    try:
        exact = await resolve_list(lists, title)
    except ToolArgumentError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if all(i.id != item_id for i in await lists.items(exact)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="item desconhecido")
    await lists.complete(exact, item_id)
    return ActionSchema(status="done", message=f"{exact}: riscado")


@router.get("/memories", response_model=MemoriesSchema)
async def list_memories(
    store: Annotated[MemoryStorePort, Depends(get_memory_store)],
) -> MemoriesSchema:
    facts = sorted(await store.all(), key=lambda f: f.created_at, reverse=True)
    return MemoriesSchema.model_validate({"memories": facts})


@router.delete("/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(
    memory_id: Name, store: Annotated[MemoryStorePort, Depends(get_memory_store)]
) -> None:
    try:
        await store.remove(memory_id)
    except MemoryNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown memory") from exc


@router.get("/diary", response_model=DiarySchema)
async def list_diary(
    diary: Diary,
    clock: Annotated[Callable[[], dt.datetime], Depends(get_wall_clock)],
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> DiarySchema:
    entries = await diary.list(clock() - dt.timedelta(days=days))
    return DiarySchema.model_validate({"entries": entries[:MAX_DIARY_ENTRIES]})


@router.delete("/diary/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_diary_entry(entry_id: Name, diary: Diary) -> None:
    try:
        await diary.remove(entry_id)
    except DiaryNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown diary entry") from exc


@router.get("/scenes", response_model=ScenesSchema)
async def list_scenes(
    scenes: Annotated[ScenesPort, Depends(get_scenes)],
) -> ScenesSchema:
    return ScenesSchema(scenes=[s.name for s in await scenes.all()])


@router.post("/scenes/{name}/run", response_model=ActionSchema)
async def run_scene(name: Name, runner: Runner, pending: Pending) -> ActionSchema:
    return await _act(runner, pending, "run_scene", {"name": name})


@router.post("/confirm", response_model=ActionSchema)
async def confirm(body: ConfirmSchema, runner: Runner, pending: Pending) -> ActionSchema:
    if not body.approve:
        pending.drop(PANEL)
        return ActionSchema(status="cancelled")
    # The explicit Confirm click is the "next utterance": it arms the action, and only the
    # argument-free confirm path can run it.
    pending.on_user_utterance(PANEL, "sim")
    output = await _run(runner, CONFIRM_ACTION, {})
    return _action(output, pending, conflict=f"{ERROR_PREFIX}{NOTHING_PENDING}")


async def _forecast(weather: WeatherPort, place: Place) -> Forecast | None:
    try:
        return await weather.forecast(place)
    except DomainError:
        return None


async def _weather(weather: WeatherPort, display: WeatherDisplay) -> WeatherSchema:
    # Like /state: the shown city and the bar chip fail on their own, never the whole body.
    try:
        place, home = await display.shown(), await display.home()
    except DomainError:
        return WeatherSchema(
            is_home=True, home=None, forecast=None, home_now=None, errors=["forecast", "home"]
        )
    shown = await _forecast(weather, place)
    at_home = shown if place == home else await _forecast(weather, home)
    return WeatherSchema(
        is_home=place == home,
        home=PlaceSchema.model_validate(home),
        forecast=None if shown is None else WeatherForecastSchema.model_validate(shown),
        home_now=None if at_home is None else WeatherForecastSchema.model_validate(at_home).current,
        errors=[name for name, f in (("forecast", shown), ("home", at_home)) if f is None],
    )


@router.get("/weather", response_model=WeatherSchema)
async def weather_now(weather: Weather, display: Display) -> WeatherSchema:
    return await _weather(weather, display)


@router.delete("/weather/display", response_model=WeatherSchema)
async def weather_home(
    runner: Runner, pending: Pending, weather: Weather, display: Display
) -> WeatherSchema:
    await _act(runner, pending, "show_weather", {})
    return await _weather(weather, display)
