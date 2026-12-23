from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.application.registry import Registry
from app.application.tools.actions import (
    CancelScheduledAction,
    ListScheduledActions,
    ScheduleAction,
)
from app.application.tools.agenda import (
    CreateEvent,
    DeleteEvent,
    ListEvents,
    RoutineTasks,
    SearchRoutine,
    UpdateEvent,
)
from app.application.tools.anything import AnythingToKnowTool
from app.application.tools.briefing import DailyBriefing
from app.application.tools.cameras import (
    CameraSnapshot,
    CloseCameraLive,
    MoveCamera,
    OpenCameraLive,
)
from app.application.tools.climate import ListClimates, SetClimate
from app.application.tools.diagnostics import DiagnosticsTool
from app.application.tools.diary import WriteDiary
from app.application.tools.documents import CreateDocument
from app.application.tools.finance import (
    AddExpense,
    AddIncome,
    CardStatusTool,
    FinanceSummary,
    MonthTotal,
    PayBill,
    PendingBills,
)
from app.application.tools.focus import SetFocus
from app.application.tools.health import HealthAlerts, HealthExam
from app.application.tools.holidays import Holidays
from app.application.tools.lights import ListLights, SetLight
from app.application.tools.lists import AddToList, CheckOff, ShowList, ShowLists
from app.application.tools.lynus import LynusStatus, StartLynus
from app.application.tools.memory import Forget, ListMemories, Remember
from app.application.tools.muse import DelegateToMuse, MuseTaskStatusTool
from app.application.tools.music import (
    ControlMusic,
    KnownUris,
    ListMusicDevices,
    ListPlaylists,
    MusicState,
    PlayMusic,
    QueueMusic,
    SearchMusic,
)
from app.application.tools.notices import Quiet
from app.application.tools.parcels import ListParcels, TrackParcel
from app.application.tools.phone import FindPhone
from app.application.tools.plans import TodayCard, UpdateCard
from app.application.tools.projects import CloseProject, OpenProject, SearchProjects
from app.application.tools.push import NotifyPhone
from app.application.tools.questions import AnswerQuestion
from app.application.tools.reminders import CancelReminder, CreateReminder, ListReminders
from app.application.tools.routine_edit import CheckinTask, CreateTask, EditTask, ShiftToday
from app.application.tools.routines import Say, SetupRoutine
from app.application.tools.scenes import DeleteScene, HomeStatus, ListScenes, RunScene, SaveScene
from app.application.tools.server import ServerStatus
from app.application.tools.voice import SetOwnerFilter
from app.application.tools.weather import GetWeather, ShowWeather, WhereAmI
from app.application.tools.weekly_report import WeeklyReportTool

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from app.application.anything import AnythingToKnow
    from app.application.briefing import Briefing
    from app.application.camera_hub import CameraHub
    from app.application.camera_live import CameraLive
    from app.application.diagnostics import Diagnostics
    from app.application.focus import Focus
    from app.application.holiday_calendar import HolidayCalendar
    from app.application.lynus import Lynus
    from app.application.notice_desk import NoticeDesk
    from app.application.owner_filter import OwnerFilter
    from app.application.parcels import ParcelService
    from app.application.phone_location import PhoneLocation
    from app.application.project_session import ProjectSession
    from app.application.questions import Questions
    from app.application.tool import Tool
    from app.application.weather_display import WeatherDisplay
    from app.application.week_data import WeekData
    from app.application.weekly_report import WeeklyReport
    from app.ports.actions import ActionStorePort
    from app.ports.calendar import CalendarPort
    from app.ports.climate import ClimatePort
    from app.ports.diary import DiaryPort
    from app.ports.document_store import DocumentStorePort
    from app.ports.embedder import EmbedderPort
    from app.ports.expenses import ExpensesPort
    from app.ports.health import HealthPort
    from app.ports.host_status import HostStatusPort
    from app.ports.knowledge import KnowledgeStorePort
    from app.ports.light import LightPort
    from app.ports.lists import TaskListsPort
    from app.ports.logger import LoggerPort
    from app.ports.memory import MemoryStorePort
    from app.ports.muse_queue import MuseQueuePort
    from app.ports.music import MusicPort
    from app.ports.plans import PlansPort
    from app.ports.push import PushPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_source import RoutineSourcePort
    from app.ports.routine_writer import RoutineWriterPort
    from app.ports.scenes import ScenesPort
    from app.ports.weather import WeatherPort


def build_tool_registry(  # noqa: PLR0912, PLR0915 - one branch per optional feature
    light: LightPort,
    climate: ClimatePort,
    music: MusicPort,
    calendar: CalendarPort,
    expenses: ExpensesPort,
    *,
    known: KnownUris | None = None,
    on_volume: Callable[[int], None] | None = None,
    reminders: tuple[ReminderStorePort, Callable[[], datetime]] | None = None,
    knowledge: tuple[KnowledgeStorePort, EmbedderPort, Sequence[str]] | None = None,
    session: ProjectSession | None = None,
    weather: tuple[WeatherPort, WeatherDisplay] | None = None,
    phone: PhoneLocation | None = None,
    lynus: Lynus | None = None,
    routine: tuple[KnowledgeStorePort, EmbedderPort] | None = None,
    notion: RoutineSourcePort | None = None,
    routine_writer: RoutineWriterPort | None = None,
    memory: tuple[MemoryStorePort, Callable[[], datetime]] | None = None,
    scenes: tuple[ScenesPort, LoggerPort, float] | None = None,
    briefing: Briefing | None = None,
    lists: TaskListsPort | None = None,
    actions: tuple[ActionStorePort, Callable[[], datetime]] | None = None,
    push: PushPort | None = None,
    health: HealthPort | None = None,
    plans: PlansPort | None = None,
    weekly: WeeklyReport | None = None,
    host_status: HostStatusPort | None = None,
    diagnostics: Diagnostics | None = None,
    documents: tuple[DocumentStorePort, WeekData | None, Callable[[], datetime]] | None = None,
    camera_hub: CameraHub | None = None,
    camera_live: CameraLive | None = None,
    muse: MuseQueuePort | None = None,
    owner_filter: OwnerFilter | None = None,
    notices: NoticeDesk | None = None,
    questions: Questions | None = None,
    holidays: tuple[HolidayCalendar, Callable[[], datetime]] | None = None,
    anything: AnythingToKnow | None = None,
    focus: Focus | None = None,
    parcels: ParcelService | None = None,
    diary: tuple[DiaryPort, Callable[[], datetime], LoggerPort, TaskListsPort | None] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    wall_clock: Callable[[], datetime] | None = None,
) -> Registry[Tool]:
    """`reminders` is the store plus the owner's wall clock; without it there are no reminders.

    `knowledge` is the index, the embedder and the project names; without it, no projects.
    `session` is the project terminal; without it, nothing opens a project.
    `weather` is the forecast source plus what the panel shows; without it, no weather.
    `phone` is where the owner's phone last was; without it, no `where_am_i` and no "aqui".
    `lynus` is the agent that drives Claude Code; without it, nothing hands it a task.
    `routine` is the index holding the owner's routine; without it, there is no routine.
    `notion` is the weekly planning, read live; it needs `reminders` for the clock.
    `memory` is the store of facts about the owner plus the clock; without it, no memory.
    `scenes` is the store, a logger and the per-step timeout; without it, no scenes.
    `briefing` is the daily summary; without it, no `daily_briefing`.
    `lists` is the shopping and to-do lists; without it, no list tools.
    `actions` is the store of scheduled device actions plus the clock; without it, none.
    `push` is the owner's phone; without it, no `notify_phone` nor
    `find_phone`.
    `health` is the exam source (Saúde app); without it, no health tools.
    `plans` is the Go/running day-by-day plans; it needs `reminders` for the clock.
    `weekly` is the weekly report; without it, no `weekly_report`.
    `host_status` is the server health snapshot; without it, no `server_status`.
    `diagnostics` is the health report of every integration; without it, no `diagnostics`.
    `documents` is the store, the week's data and the clock; without it, no `create_document`.
    `camera_hub` is the camera frames and PTZ; without it, no `camera_snapshot`/`move_camera`.
    `camera_live` is the live video view; without it, no `open_camera_live`/`close_camera_live`.
    `muse` is the task queue shared with the Muse bridge; without it, no Muse tools.
    `owner_filter` relays "only my voice" to the voice client; without it, no `set_owner_filter`.
    `notices` is the gate of what Byte says on its own; without it, no `quiet`.
    `questions` is what Byte asked on its own; without it, no `answer_question`.
    `holidays` is the holiday calendar plus the clock; without it, no `holidays`.
    `anything` is what the owner should know now; without it, no `anything_to_know`.
    `focus` is focus mode (it runs the scene "foco" when `scenes` has one); without it, no `focus`.
    `diary` is the store, the clock, a logger and the lists that keep for good (None: tasks are not
    offered); without it, no `write_diary`.
    `parcels` is the list of orders; without it, no `track_parcel`/`list_parcels`.
    `sleep` waits while a camera moves (tests pass a fake).
    `wall_clock` is the owner's clock for the money tools; defaults to the reminders' clock."""
    known = known or KnownUris()
    money_clock = wall_clock or (reminders[1] if reminders else lambda: datetime.now(UTC))
    registry: Registry[Tool] = Registry()
    # a list: a tuple grown by += in each branch makes pyright track every branch combination
    tools: list[Tool] = [
        ListLights(light),
        SetLight(light),
        ListClimates(climate),
        SetClimate(climate),
        MusicState(music),
        ListMusicDevices(music),
        SearchMusic(music, known),
        ListPlaylists(music, known),
        PlayMusic(music, known),
        ControlMusic(music, on_volume),
        QueueMusic(music, known),
        ListEvents(calendar),
        CreateEvent(calendar),
        UpdateEvent(calendar),
        DeleteEvent(calendar),
        AddExpense(expenses),
        MonthTotal(expenses),
        FinanceSummary(expenses, money_clock),
        PendingBills(expenses, money_clock),
        PayBill(expenses, money_clock),
        AddIncome(expenses, money_clock),
        CardStatusTool(expenses, money_clock),
        HomeStatus(light, climate, music),
    ]
    focus_scene = None
    if scenes is not None:
        store, log, step_timeout = scenes
        run_scene = RunScene(
            store, registry.get, log, step_timeout
        )  # reads the registry at run time
        focus_scene = (store, run_scene, step_timeout)
        tools += (
            ListScenes(store),
            SaveScene(store, light, climate),
            DeleteScene(store),
            run_scene,
        )
    if actions is not None:
        action_store, action_clock = actions
        tools += (
            ScheduleAction(action_store, registry.get, action_clock),  # reads the registry later
            ListScheduledActions(action_store, action_clock),
            CancelScheduledAction(action_store, action_clock),
        )
    if reminders is not None:
        store, clock = reminders
        tools += (
            CreateReminder(store, clock),
            ListReminders(store, clock),
            CancelReminder(store, clock),
            Say(store, clock, briefing),
        )
    if scenes is not None and actions is not None:
        tools += (SetupRoutine(scenes[0], actions[0], actions[1], light, climate),)
    if memory is not None:
        tools += (Remember(*memory), Forget(memory[0]), ListMemories(memory[0]))
    if routine is not None:
        tools += (SearchRoutine(*routine),)
    if notion is not None and reminders is not None:
        tools += (RoutineTasks(notion, reminders[1]),)
        if routine_writer is not None:
            clock = reminders[1]
            tools += (
                CheckinTask(notion, routine_writer, clock),
                EditTask(notion, routine_writer, clock),
                CreateTask(routine_writer),
                ShiftToday(notion, routine_writer, clock),
            )
    if plans is not None and reminders is not None:
        tools += (TodayCard(plans, reminders[1]), UpdateCard(plans))
    if lists is not None:
        tools += (ShowLists(lists), ShowList(lists), AddToList(lists), CheckOff(lists))
    if briefing is not None:
        tools += (DailyBriefing(briefing),)
    if parcels is not None:
        tools += (TrackParcel(parcels), ListParcels(parcels))
    if focus is not None:
        tools += (SetFocus(focus, focus_scene),)
    if diary is not None:
        store, clock, log, todo = diary
        tools += (WriteDiary(store, clock, log, questions=questions, lists=todo),)
    if anything is not None:
        tools += (AnythingToKnowTool(anything),)
    if documents is not None:
        tools += (CreateDocument(*documents),)
    if camera_hub is not None:
        tools += (CameraSnapshot(camera_hub), MoveCamera(camera_hub, sleep))
    if camera_live is not None:
        tools += (OpenCameraLive(camera_live), CloseCameraLive(camera_live))
    if muse is not None:
        tools += (DelegateToMuse(muse), MuseTaskStatusTool(muse))
    if notices is not None:
        tools += (Quiet(notices, focus),)
    if questions is not None:
        tools += (AnswerQuestion(questions),)
    if holidays is not None:
        tools += (Holidays(*holidays),)
    if owner_filter is not None:
        tools += (SetOwnerFilter(owner_filter),)
    if weekly is not None:
        tools += (WeeklyReportTool(weekly),)
    if knowledge is not None:
        tools += (SearchProjects(*knowledge),)
    if session is not None:
        tools += (OpenProject(session), CloseProject(session))
    if weather is not None:
        tools += (GetWeather(*weather, phone=phone), ShowWeather(*weather, phone=phone))
    if phone is not None:
        tools += (WhereAmI(phone, money_clock),)
    if push is not None:
        tools += (NotifyPhone(push), FindPhone(push))
    if health is not None:
        tools += (HealthExam(health), HealthAlerts(health))
    if host_status is not None:
        tools += (ServerStatus(host_status, money_clock),)
    if diagnostics is not None:
        tools += (DiagnosticsTool(diagnostics),)
    if lynus is not None:
        tools += (StartLynus(lynus), LynusStatus(lynus))
    for tool in tools:
        registry.register(tool.spec.name, tool)
    return registry
