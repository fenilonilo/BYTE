from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import time
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, cast
from zoneinfo import ZoneInfo

from fastapi import Depends
from openai import AsyncOpenAI

from app.adapters.files.cached_speech import CachedSpeech
from app.adapters.files.documents_dir import FileDocuments
from app.adapters.files.file_plans import FILES as PLAN_FILES, FilePlans
from app.adapters.files.json_actions import JsonActionStore
from app.adapters.files.json_conversation_store import JsonConversationStore
from app.adapters.files.json_device_grants import JsonDeviceGrantStore
from app.adapters.files.json_diary import JsonDiary
from app.adapters.files.json_host_status import JsonHostStatus
from app.adapters.files.json_memory_store import JsonMemoryStore
from app.adapters.files.json_parcels import JsonParcelStore
from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_scenes import JsonScenes
from app.adapters.files.json_state import JsonState
from app.adapters.files.local_documents import LocalDocuments
from app.adapters.firebase.firebase_push import FirebasePush, read_key
from app.adapters.go2rtc.go2rtc_video import Go2rtcVideo
from app.adapters.logging.structlog_logger import StructlogLogger
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_conversation_store import InMemoryConversationStore
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_knowledge import InMemoryKnowledge
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_lists import InMemoryLists
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.silent_speech import SilentSpeech
from app.adapters.memory.unavailable import (
    UnavailableChatModel,
    UnavailableHolidays,
    UnavailableLive,
    UnavailableWeather,
)
from app.adapters.notion.notion_routine import NotionRoutine
from app.adapters.ntfy.ntfy_push import NtfyPush
from app.adapters.onvif.onvif_camera import CameraSettings as OnvifCameraSettings, OnvifCamera
from app.adapters.openai.chat_model import OpenAIChatModel
from app.adapters.openai.live_session import OpenAILiveSessionAdapter
from app.adapters.saude.saude_health import SaudeHealth
from app.adapters.sqlite.muse_queue import SqliteMuseQueue
from app.api.live_slot import LiveSlot
from app.application import diagnostic_probes as probes
from app.application.anything import (
    AnythingToKnow,
    HeldAndMissed,
    broken_now,
    holiday_ahead,
    rain_today,
    server_now,
    unless_muted,
)
from app.application.block_alerts import BlockAlerts
from app.application.briefing import Briefing, BriefingSchedule
from app.application.camera_hub import CameraHub
from app.application.camera_live import CameraLive
from app.application.claude_bridge import ClaudeBridge
from app.application.device_auth import DeviceAuth
from app.application.diagnostics import CheckSpec, Diagnostics
from app.application.document_hub import DocumentHub
from app.application.focus import Focus
from app.application.habits import HabitLog
from app.application.holiday_calendar import HolidayCalendar
from app.application.knowledge_indexer import KnowledgeIndexer
from app.application.lynus import Lynus, LynusLimits
from app.application.muse_hub import MuseHub
from app.application.music_ducker import MusicDucker
from app.application.notice_desk import NoticeDesk
from app.application.owner_filter import OwnerFilter
from app.application.parcels import ParcelService
from app.application.pending_actions import PendingActionStore
from app.application.phone_location import PhoneLocation
from app.application.phone_notices import PhoneNotices
from app.application.presence import Presence
from app.application.project_session import ProjectSession
from app.application.questions import Questions
from app.application.reminder_hub import ReminderHub
from app.application.routine_sync import RoutineSync
from app.application.scheduled_actions import ActionScheduler
from app.application.server_speaker import ServerSpeaker
from app.application.status import Attention, StatusHub, server_trouble, study_streak
from app.application.today import TodayTimeline
from app.application.tool_runner import ToolRunner
from app.application.tools.agenda import NOTION_DOC, ROUTINE
from app.application.tools.catalog import build_tool_registry
from app.application.tools.lists import lists_briefing
from app.application.tools.music import KnownUris
from app.application.triggers import (
    BillDue,
    BlockDone,
    HabitOffer,
    HolidayEve,
    PresenceActions,
    RunWeather,
)
from app.application.use_cases.process_chat_message import ProcessChatMessage
from app.application.use_cases.run_live_session import LiveLimits, RunLiveSession
from app.application.weather_display import WeatherDisplay
from app.application.week_data import WeekData
from app.application.weekly_report import WeeklyReport
from app.config import Settings, load_settings, provider_problem
from app.domain.briefing import bills_line
from app.domain.diagnostics import RuntimeIssue
from app.domain.phrases import Phrases
from app.domain.plans import BlockAlert, parse_block_alerts
from app.domain.projects import Project
from app.domain.reminders import PARCEL_KIND
from app.domain.weekly import WeeklySchedule, parse_weekly_report

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from google import genai

    from app.adapters.google.gmail_orders import GmailOrders
    from app.adapters.pacotevicio.tracker import PacoteVicioTracker
    from app.adapters.web.link_source import LinkSource
    from app.application.diagnostics import ProbeResult
    from app.application.proactive import Trigger
    from app.application.registry import Registry
    from app.application.tool import Tool
    from app.application.tools.actions import ScheduleAction
    from app.ports.actions import ActionStorePort
    from app.ports.calendar import CalendarPort
    from app.ports.camera import CameraPort
    from app.ports.chat_model import ChatModelPort
    from app.ports.climate import ClimatePort
    from app.ports.conversation_store import ConversationStorePort
    from app.ports.diary import DiaryPort
    from app.ports.document_store import DocumentStorePort
    from app.ports.embedder import EmbedderPort
    from app.ports.expenses import ExpensesPort
    from app.ports.health import HealthPort
    from app.ports.holidays import HolidayPort
    from app.ports.host_status import HostStatusPort
    from app.ports.knowledge import KnowledgeStorePort
    from app.ports.light import LightPort
    from app.ports.lists import TaskListsPort
    from app.ports.live_session import LiveSessionPort
    from app.ports.live_video import LiveVideoPort
    from app.ports.logger import LoggerPort
    from app.ports.memory import MemoryStorePort
    from app.ports.muse_queue import MuseQueuePort
    from app.ports.music import MusicPort
    from app.ports.parcels import ParcelSourcePort
    from app.ports.plans import PlansPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_writer import RoutineWriterPort
    from app.ports.scenes import ScenesPort
    from app.ports.speech import SpeechPort
    from app.ports.state import StatePort
    from app.ports.weather import WeatherPort


@lru_cache
def get_settings() -> Settings:
    return load_settings()


@lru_cache
def get_wall_clock() -> Callable[[], datetime]:
    tz = ZoneInfo(get_settings().timezone)
    return lambda: datetime.now(tz)


@lru_cache
def get_logger() -> LoggerPort:
    return StructlogLogger()


@lru_cache
def get_runtime_issues() -> list[RuntimeIssue]:
    """Features that could not be built; the diagnostics report lists them."""
    return []


def _unavailable(feature: str, exc: BaseException) -> None:
    reason = f"indisponível ({type(exc).__name__})"
    get_runtime_issues().append(RuntimeIssue(feature, reason))
    get_logger().warning(f"{feature}.unavailable", reason=type(exc).__name__)


def _degrade[T](feature: str, build: Callable[[], T], fallback: Callable[[], T]) -> T:
    """A feature that fails to build is absent, never a reason to stop the boot or a request."""
    try:
        return build()
    except Exception as exc:
        _unavailable(feature, exc)
        return fallback()


@lru_cache
def get_store() -> ConversationStorePort:
    settings = get_settings()

    def memory() -> ConversationStorePort:
        return InMemoryConversationStore(settings.max_conversations)

    if settings.conversations_path in ("", "memory"):
        return memory()
    return _degrade(
        "conversations",
        lambda: JsonConversationStore(
            Path(settings.conversations_path),
            settings.max_conversations,
            max(settings.history_limit, 50),
            get_logger(),
        ),
        memory,
    )


BILLS_AHEAD_DAYS = 3


@lru_cache
def get_pending() -> PendingActionStore:
    return PendingActionStore(time.monotonic)


# The three device groups pick the real adapter when it is configured and the in-memory one
# otherwise, so the whole service runs without hardware. The lifespan logs which one is active.
# Real adapters are imported lazily: their packages live in optional extras (tuya, thinq, spotify).


@lru_cache
def get_light() -> LightPort:
    lights = get_settings().tuya_lights
    if not lights:
        return InMemoryLight()

    def build() -> LightPort:
        from app.adapters.tuya.tuya_light import (  # noqa: PLC0415 - optional extra
            TuyaLight,
            TuyaLightDevice,
        )

        return TuyaLight(
            {
                name: TuyaLightDevice(
                    s.device_id, s.address, s.local_key.get_secret_value(), s.version
                )
                for name, s in lights.items()
            }
        )

    return _degrade("lights", build, InMemoryLight)


@lru_cache
def get_climate() -> ClimatePort:
    settings = get_settings()
    if settings.thinq_access_secret is None:
        return InMemoryClimate()
    secret = settings.thinq_access_secret

    def build() -> ClimatePort:
        from app.adapters.thinq.thinq_climate import ThinQClimate  # noqa: PLC0415 - optional extra

        return ThinQClimate(
            secret.get_secret_value(), settings.thinq_country, settings.thinq_client_id
        )

    return _degrade("climate", build, InMemoryClimate)


@lru_cache
def get_music() -> MusicPort:
    settings = get_settings()
    if settings.spotify_client_id is None or settings.spotify_refresh_token is None:
        return InMemoryMusic()
    client_id, token = settings.spotify_client_id, settings.spotify_refresh_token

    def build() -> MusicPort:
        from app.adapters.spotify.spotify_music import (  # noqa: PLC0415 - optional extra
            SpotifyMusic,
        )

        return SpotifyMusic(client_id, token.get_secret_value(), settings.spotify_device)

    return _degrade("music", build, InMemoryMusic)


@lru_cache
def get_calendar() -> CalendarPort:
    s = get_settings()
    if (
        s.google_client_id is None
        or s.google_client_secret is None
        or s.google_refresh_token is None
    ):
        return InMemoryCalendar()
    cid, secret, token = s.google_client_id, s.google_client_secret, s.google_refresh_token

    def build() -> CalendarPort:
        from app.adapters.google.google_calendar import (  # noqa: PLC0415 - optional extra
            GoogleCalendar,
        )

        return GoogleCalendar(
            cid,
            secret.get_secret_value(),
            token.get_secret_value(),
            s.google_calendar_id,
            ZoneInfo(s.timezone),
        )

    return _degrade("calendar", build, InMemoryCalendar)


@lru_cache
def get_lists() -> TaskListsPort:
    s = get_settings()
    if (
        s.google_client_id is None
        or s.google_client_secret is None
        or s.google_refresh_token is None
    ):
        return InMemoryLists()
    cid, secret, token = s.google_client_id, s.google_client_secret, s.google_refresh_token

    def build() -> TaskListsPort:
        from app.adapters.google.google_tasks import GoogleTasks  # noqa: PLC0415 - optional extra

        return GoogleTasks(cid, secret.get_secret_value(), token.get_secret_value())

    return _degrade("tasks", build, InMemoryLists)


@lru_cache
def get_expenses() -> ExpensesPort:
    s = get_settings()
    if s.finflow_mcp_url is None or s.finflow_mcp_token is None:
        return InMemoryExpenses()
    url, token = s.finflow_mcp_url, s.finflow_mcp_token

    def build() -> ExpensesPort:
        from app.adapters.finflow.client import FinFlowClient  # noqa: PLC0415 - optional extra
        from app.adapters.finflow.finflow_finance import FinFlowFinance  # noqa: PLC0415

        return FinFlowFinance(FinFlowClient(url, token.get_secret_value(), s.finflow_timeout).call)

    return _degrade("finance", build, InMemoryExpenses)


@lru_cache
def get_reminder_store() -> ReminderStorePort:
    return JsonReminderStore(Path(get_settings().reminders_path))


@lru_cache
def get_action_store() -> ActionStorePort:
    return JsonActionStore(Path(get_settings().actions_path))


@lru_cache
def get_memory_store() -> MemoryStorePort:
    return JsonMemoryStore(Path(get_settings().memory_path))


@lru_cache
def get_diary() -> DiaryPort:
    return JsonDiary(Path(get_settings().diary_dir))


@lru_cache
def get_pacotevicio() -> PacoteVicioTracker | None:
    """The tracking source; off without BYTE_PACOTEVICIO_KEY."""
    key = get_settings().pacotevicio_key
    if key is None:
        return None

    def build() -> PacoteVicioTracker | None:
        from app.adapters.pacotevicio.tracker import (  # noqa: PLC0415 - optional extra
            PacoteVicioTracker,
        )

        return PacoteVicioTracker(key, get_state(), get_logger())

    return _degrade("parcels.tracker", build, lambda: None)


@lru_cache
def get_link_source() -> LinkSource | None:
    """Reads linked tracking pages; off without a chat model."""
    if isinstance(get_chat_model(), UnavailableChatModel):
        return None

    def build() -> LinkSource:
        from app.adapters.web.link_source import LinkSource  # noqa: PLC0415 - optional extra

        settings = get_settings()
        if settings.chat_provider != "gemini":
            return LinkSource(get_chat_model(), get_state(), get_logger())
        from app.adapters.gemini.chat_model import (  # noqa: PLC0415 - optional extra
            GeminiChatModel,
        )

        # its own model: the chat one searches the web, and a stranger's page must reach no tool
        model = GeminiChatModel(
            get_gemini(),
            settings.gemini_chat_model,
            thinking=settings.gemini_thinking_level,
            search=False,
        )
        return LinkSource(model, get_state(), get_logger())

    return _degrade("parcels.links", build, lambda: None)


@lru_cache
def get_gmail_orders() -> GmailOrders | None:
    """Store order e-mails; off without BYTE_GMAIL_REFRESH_TOKEN and the Google client."""
    s = get_settings()
    cid, secret, token = s.google_client_id, s.google_client_secret, s.gmail_refresh_token
    if cid is None or secret is None or token is None:
        return None

    def build() -> GmailOrders | None:
        from app.adapters.google.gmail_orders import GmailOrders  # noqa: PLC0415 - optional extra

        return GmailOrders(cid, secret, token, get_state(), get_logger())

    return _degrade("parcels.gmail", build, lambda: None)


@lru_cache
def get_parcel_sources() -> tuple[ParcelSourcePort, ...]:
    """Only the configured ones."""
    sources = (get_pacotevicio(), get_gmail_orders(), get_link_source())
    return tuple(s for s in sources if s is not None)


@lru_cache
def get_parcels() -> ParcelService:
    return ParcelService(
        JsonParcelStore(Path(get_settings().parcels_path)),
        get_parcel_sources(),
        get_reminder_store(),
        get_wall_clock(),
        get_logger(),
        # through the hub: it also forgets what the desk was holding
        cancel=lambda rid: get_reminder_hub().forget(rid),
        muted=lambda: get_notice_desk().is_muted(PARCEL_KIND),
        probe_seconds=min(6.0, get_settings().tool_timeout_seconds * 0.6),
    )


@lru_cache
def get_phone_notices() -> PhoneNotices:
    return PhoneNotices(get_parcels(), get_state(), get_wall_clock(), get_logger())


@lru_cache
def get_scenes() -> ScenesPort:
    return JsonScenes(Path(get_settings().scenes_path))


@lru_cache
def get_device_auth() -> DeviceAuth:
    # no settings on purpose: a bad token must get a 401 even before the config is readable
    return DeviceAuth(JsonDeviceGrantStore(Path("data/devices.json")), lambda: datetime.now(UTC))


@lru_cache
def get_local_speech() -> SpeechPort:
    model = get_settings().piper_model
    if model is None:
        return SilentSpeech()

    def build() -> SpeechPort:
        from app.adapters.piper.piper_speech import PiperSpeech  # noqa: PLC0415 - optional extra

        return PiperSpeech(model)

    # a voice file left behind must not stop the boot: reminders still arrive as a beep
    return _degrade("speech", build, SilentSpeech)


def _cached_speech(primary: SpeechPort | None) -> CachedSpeech:
    s = get_settings()
    return CachedSpeech(
        primary,
        get_local_speech(),
        Path(s.speech_cache_dir),
        voice=s.gemini_voice,
        model=s.gemini_tts_model,
        log=get_logger(),
        clock=get_wall_clock(),
    )


def _gemini_voice_on() -> bool:
    s = get_settings()
    return s.speech_provider == "gemini" and provider_problem(s, "gemini") is None


@lru_cache
def get_speech() -> SpeechPort:
    """What says a reminder: the local voice, or Gemini's in front of it when the owner asks."""
    if not _gemini_voice_on():
        return get_local_speech()

    def build() -> SpeechPort:
        from app.adapters.gemini.speech import GeminiSpeech  # noqa: PLC0415 - optional extra

        s = get_settings()
        return _cached_speech(GeminiSpeech(get_gemini(), s.gemini_tts_model, s.gemini_voice))

    return _degrade("speech.gemini", build, get_local_speech)


@lru_cache
def get_alarm_speech() -> SpeechPort:
    """An alarm rings at once: what is already cached or the local voice, never the network."""
    return _cached_speech(None) if _gemini_voice_on() else get_local_speech()


def _speech_check(s: Settings) -> Callable[[], Awaitable[ProbeResult]] | None:
    """Probes the local voice only: asking Gemini would be billed on every report."""
    gemini = s.speech_provider == "gemini"
    if gemini and (problem := provider_problem(s, "gemini")) is not None:
        return probes.fixed(("degraded", problem.removeprefix("modelo indisponível: ")))
    if s.piper_model:
        return probes.speech(get_local_speech())
    if gemini:
        return probes.fixed(("degraded", "sem BYTE_PIPER_MODEL: alarmes e falhas só com bipe"))
    return None


@lru_cache
def get_plans() -> PlansPort | None:
    """The owner's Go/running plans; off unless BYTE_PLANS_DIR points at an existing folder."""
    folder = get_settings().plans_dir
    if not folder:
        return None
    if not Path(folder).is_dir():
        get_logger().warning("plans.unavailable", reason="no_directory")
        return None
    return FilePlans(Path(folder), get_wall_clock())


def get_block_alerts() -> tuple[BlockAlert, ...]:
    return parse_block_alerts(get_settings().block_alerts) if get_plans() else ()


@lru_cache
def get_firebase() -> FirebasePush | None:
    """Notifications in the Byte app; on once the Firebase key file exists."""
    s = get_settings()
    key = Path(s.firebase_key)
    if not key.is_file():
        return None
    return _degrade(
        "firebase", lambda: FirebasePush(read_key(key), Path(s.phone_tokens_path)), lambda: None
    )


@lru_cache
def get_push() -> FirebasePush | NtfyPush | None:
    """The owner's phone: the Byte app through Firebase, else self-hosted ntfy, else off."""
    if (firebase := get_firebase()) is not None:
        return firebase
    s = get_settings()
    if not s.ntfy_url:
        return None
    return NtfyPush(s.ntfy_url, s.ntfy_token.get_secret_value() if s.ntfy_token else None)


@lru_cache
def get_health() -> HealthPort | None:
    """The owner's exams from the Saúde app; off without the URL and the password."""
    s = get_settings()
    if not s.saude_url or s.saude_password is None:
        return None
    return SaudeHealth(s.saude_url, s.saude_password.get_secret_value())


@lru_cache
def get_host_status() -> HostStatusPort | None:
    """The host-side status snapshot; off without BYTE_HOST_STATUS_PATH."""
    path = get_settings().host_status_path
    return JsonHostStatus(Path(path)) if path else None


@lru_cache
def get_state() -> StatePort:
    return JsonState(Path(get_settings().state_dir))


@lru_cache
def get_presence() -> Presence:
    presence = Presence(get_state(), get_wall_clock(), get_logger())
    # built on the first change: the actions need the runner, which leads back here
    presence.on_change(lambda arrived: get_presence_actions().presence_changed(arrived))
    return presence


@lru_cache
def get_notice_desk() -> NoticeDesk:
    return NoticeDesk(
        get_state(),
        get_wall_clock(),
        get_settings().quiet_window(),
        talking=lambda: get_live_slot().busy,
        away=get_presence().away,
        focused=_focused,
    )


async def _focused() -> bool:
    return await get_focus().until() is not None


@lru_cache
def get_focus() -> Focus:
    return Focus(
        get_state(),
        get_wall_clock(),
        reminders=get_reminder_store(),
        log=get_logger(),
        phrases=get_phrases(),
    )


@lru_cache
def get_attention() -> Attention:
    return Attention()


@lru_cache
def get_status_hub() -> StatusHub:
    clock, notion, host = get_wall_clock(), get_notion(), get_host_status()
    return StatusHub(
        get_focus().until,
        clock,
        get_logger(),
        streak=None if notion is None else study_streak(notion, clock),
        trouble=None if host is None else server_trouble(host, clock),
        attention=get_attention(),
    )


@lru_cache
def get_habit_log() -> HabitLog:
    return HabitLog(get_state(), get_wall_clock(), get_logger())


@lru_cache
def get_questions() -> Questions:
    # the hub is built on first use: it needs these questions
    return Questions(
        get_state(), get_wall_clock(), forget=lambda rid: get_reminder_hub().forget(rid)
    )


@lru_cache
def get_holiday_port() -> HolidayPort:

    def build() -> HolidayPort:
        from app.adapters.brasilapi.holidays import (  # noqa: PLC0415 - optional extra
            BrasilApiHolidays,
        )

        return BrasilApiHolidays()

    return _degrade("holidays", build, UnavailableHolidays)


@lru_cache
def get_holiday_calendar() -> HolidayCalendar:
    return HolidayCalendar(get_holiday_port(), get_state(), get_wall_clock(), get_logger())


@lru_cache
def get_phrases() -> Phrases:
    return Phrases()


@lru_cache
def get_reminder_hub() -> ReminderHub:
    return ReminderHub(
        get_reminder_store(),
        get_speech(),
        get_calendar(),
        get_logger(),
        phone=get_push(),
        push_after=timedelta(seconds=get_settings().push_after_seconds),
        desk=get_notice_desk(),
        asked=get_questions().delivered,
        phrases=get_phrases(),
        alarm_speech=get_alarm_speech(),
    )


@lru_cache
def get_notify_slot() -> LiveSlot:
    return LiveSlot()


@lru_cache
def get_server_speaker() -> ServerSpeaker:
    return ServerSpeaker()


@lru_cache
def get_owner_filter() -> OwnerFilter:
    return OwnerFilter()


@lru_cache
def get_known_uris() -> KnownUris:
    return KnownUris()


@lru_cache
def get_ducker() -> MusicDucker:
    return MusicDucker(get_music(), get_logger(), get_settings().live_duck_percent)


def get_project_names() -> tuple[str, ...]:
    return tuple(p.name for p in get_settings().project_list())


@lru_cache
def get_embedder() -> EmbedderPort | None:
    """Local embeddings; None when the 'embed' extra is missing (no projects, no routine)."""
    s = get_settings()

    def build() -> EmbedderPort | None:
        from app.adapters.fastembed.embedder import FastEmbedder  # noqa: PLC0415 - optional extra

        return FastEmbedder(s.embedding_model, s.embedding_cache)

    return _degrade("embeddings", build, lambda: None)


@lru_cache
def get_knowledge() -> KnowledgeStorePort:
    url = get_settings().database_url
    if url is None:
        return InMemoryKnowledge()

    def build() -> KnowledgeStorePort:
        from app.adapters.postgres.knowledge_store import (  # noqa: PLC0415 - optional extra
            PostgresKnowledge,
        )

        return PostgresKnowledge(url.get_secret_value())

    return _degrade("postgres", build, InMemoryKnowledge)


@lru_cache
def routine_indexed() -> bool:
    """The routine rides on the project index; without the embed extra there is no routine."""
    return get_embedder() is not None


def _save_atomically(path: Path) -> Callable[[str], None]:
    def save(text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)  # the indexer never reads half a file

    return save


@lru_cache
def get_notion() -> NotionRoutine | None:
    """The owner's Notion planning; off without the token and both ids."""
    s = get_settings()
    if s.notion_token is None or not (s.notion_routine_page and s.notion_tasks_db):
        return None
    # under the tool timeout, so a slow Notion reports a failure instead of "estado desconhecido"
    timeout = min(10.0, s.tool_timeout_seconds * 0.8)
    return NotionRoutine(
        s.notion_token.get_secret_value(), s.notion_routine_page, s.notion_tasks_db, timeout
    )


def get_routine_writer() -> RoutineWriterPort | None:
    return get_notion()


@lru_cache
def get_routine_sync() -> RoutineSync | None:
    """Notion's weekly planning copied beside the routine; off without Notion or the index."""
    source = get_notion()
    if source is None or not routine_indexed():
        return None
    target = Path(get_settings().routine_path).with_name(NOTION_DOC)
    return RoutineSync(source, _save_atomically(target), get_wall_clock(), get_logger())


@lru_cache
def get_indexer() -> KnowledgeIndexer | None:
    projects = get_settings().project_list()
    if routine_indexed():
        path = Path(get_settings().routine_path)
        projects += (Project(ROUTINE, str(path.parent), (path.name, NOTION_DOC)),)
    if not projects or (embedder := get_embedder()) is None:
        return None
    return KnowledgeIndexer(projects, LocalDocuments(), embedder, get_knowledge(), get_logger())


@lru_cache
def get_project_session() -> ProjectSession | None:
    """The terminal exists only where `claude` and a pty do: today, Windows under uvicorn."""
    s = get_settings()
    projects = s.project_list()
    if not projects:
        return None
    command = shutil.which(s.claude_command)
    if command is None:
        get_logger().warning("projects.terminal_unavailable", reason="claude_not_found")
        return None
    try:
        from app.adapters.pty.winpty_terminal import (  # noqa: PLC0415 - optional extra
            WinPtyTerminal,
        )
    except ImportError:
        get_logger().warning("projects.terminal_unavailable", reason="no_pty")
        return None
    hooks = Path(s.claude_hooks_path).resolve()

    def build() -> ProjectSession | None:
        hooks.parent.mkdir(parents=True, exist_ok=True)
        hooks.write_text(json.dumps(get_claude_bridge().settings()), encoding="utf-8")
        return ProjectSession(
            WinPtyTerminal(),
            projects,
            [command],
            dict(os.environ),
            get_logger(),
            bridge=(get_claude_bridge(), str(hooks)),
        )

    return _degrade("terminal", build, lambda: None)


@lru_cache
def get_claude_bridge() -> ClaudeBridge:
    return ClaudeBridge(get_settings().claude_hook_url, get_logger(), attention=get_attention())


@lru_cache
def get_lynus() -> Lynus | None:
    """Lynus needs the project terminal and Google's coding model, whatever Byte's provider is."""
    s = get_settings()
    session = get_project_session()
    if session is None:
        return None
    if s.gemini_api_key is None:
        get_logger().warning("lynus.unavailable", reason="no_gemini_key")
        return None

    def build() -> Lynus | None:
        from app.adapters.gemini.chat_model import (  # noqa: PLC0415 - optional extra
            GeminiChatModel,
        )

        return Lynus(
            GeminiChatModel(get_gemini(), s.lynus_model, thinking=s.lynus_thinking),
            session,
            get_claude_bridge(),
            LocalDocuments(),
            s.project_list(),
            log=get_logger(),
            clock=get_wall_clock(),
            limits=LynusLimits(max_turns=s.lynus_max_turns, turn_seconds=s.lynus_turn_minutes * 60),
            trust_file=str(Path.home() / ".claude.json"),
            phone=get_push(),
            attention=get_attention(),
        )

    return _degrade("lynus", build, lambda: None)


@lru_cache
def get_terminal_slot() -> LiveSlot:
    return LiveSlot()


@lru_cache
def get_panel_slot() -> LiveSlot:
    return LiveSlot()


@lru_cache
def get_weather() -> WeatherPort:

    def build() -> WeatherPort:
        from app.adapters.openmeteo.open_meteo_weather import (  # noqa: PLC0415 - optional extra
            OpenMeteoWeather,
        )

        return OpenMeteoWeather()

    return _degrade("weather", build, UnavailableWeather)


@lru_cache
def get_phone_location() -> PhoneLocation:
    return PhoneLocation()


@lru_cache
def get_weather_display() -> WeatherDisplay:
    return WeatherDisplay(get_weather(), get_settings().weather_home)


async def _bills_section() -> str | None:
    today = get_wall_clock()().date()
    ahead = today + timedelta(days=BILLS_AHEAD_DAYS)
    months = {(today.year, today.month), (ahead.year, ahead.month)}
    bills = [b for y, m in sorted(months) for b in await get_expenses().bills(y, m)]
    return bills_line(bills, today, BILLS_AHEAD_DAYS)


@lru_cache
def get_briefing() -> Briefing:
    s = get_settings()
    return Briefing(
        get_weather(),
        get_weather_display(),
        get_calendar(),
        get_reminder_store(),
        get_notion(),
        get_wall_clock(),
        [lambda: lists_briefing(get_lists()), _bills_section, get_parcels().day_line],
        owner=s.owner_name,
        holidays=get_holiday_calendar(),
    )


def get_today() -> TodayTimeline:
    return TodayTimeline(
        get_calendar(),
        get_reminder_store(),
        get_action_store(),
        get_expenses(),
        clock=get_wall_clock(),
        log=get_logger(),
        routine=get_notion(),
        alerts=get_block_alerts(),
        holidays=get_holiday_calendar(),
        parcels=get_parcels().visible,
    )


@lru_cache
def get_week_data() -> WeekData:
    return WeekData(get_notion(), get_expenses(), get_calendar(), get_wall_clock())


@lru_cache
def get_documents() -> DocumentStorePort | None:
    """Documents Claude writes on the host; off unless BYTE_DOCS_DIR is set."""
    folder = get_settings().docs_dir
    return FileDocuments(Path(folder)) if folder else None


@lru_cache
def get_muse_queue() -> MuseQueuePort | None:
    """Task queue shared with the Muse bridge; off unless BYTE_MUSE_QUEUE_PATH is set."""
    s = get_settings()
    if not s.muse_queue_path:
        return None
    return SqliteMuseQueue(Path(s.muse_queue_path), Path(s.muse_history_path), get_wall_clock())


@lru_cache
def get_document_hub() -> DocumentHub | None:
    if (store := get_documents()) is None:
        return None
    return DocumentHub(store, get_reminder_store(), get_push(), get_wall_clock(), get_logger())


@lru_cache
def get_muse_hub() -> MuseHub | None:
    if (queue := get_muse_queue()) is None:
        return None
    return MuseHub(queue, get_reminder_store(), get_push(), get_wall_clock(), get_logger())


@lru_cache
def get_camera_port() -> CameraPort | None:
    if not (cams := get_settings().camera_list()):
        return None
    mapped = [
        OnvifCameraSettings(c.name, c.host, c.onvif_port, c.user, c.password.get_secret_value())
        for c in cams
    ]
    return OnvifCamera(mapped, get_wall_clock(), get_logger())


@lru_cache
def get_camera_hub() -> CameraHub | None:
    port = get_camera_port()
    return CameraHub(port) if port is not None else None


@lru_cache
def get_live_video() -> LiveVideoPort | None:
    url = get_settings().go2rtc_url
    return Go2rtcVideo(url, get_logger()) if url else None


@lru_cache
def get_camera_live() -> CameraLive | None:
    port, video = get_camera_port(), get_live_video()
    if port is None or video is None:
        return None
    return CameraLive(port, video, get_wall_clock())


@lru_cache
def get_weekly_report() -> WeeklyReport:
    return WeeklyReport(get_notion(), get_expenses(), get_wall_clock(), diary=get_diary())


def get_weekly_schedule() -> WeeklySchedule | None:
    return parse_weekly_report(get_settings().weekly_report)


def get_routine_nudge_time() -> dt.time | None:
    """When the evening nudge runs; off unless Notion is configured and the time is set."""
    s = get_settings()
    return s.routine_nudge_time if get_notion() is not None else None


def get_briefing_schedule() -> BriefingSchedule | None:
    s = get_settings()
    if s.briefing_time is None:
        return None
    return BriefingSchedule(s.briefing_time, s.briefing_day_set())


type Probe = Callable[[], Awaitable[ProbeResult]]


def _present[T](value: T | None) -> T:
    assert value is not None  # the gate only builds a probe for a configured integration
    return value


def _gate(needs: dict[str, bool], probe: Callable[[], Probe]) -> Probe | None:
    """None when none of the variables is set (off); an error naming the missing ones; the probe."""
    missing = [name for name, present in needs.items() if not present]
    if len(missing) == len(needs):
        return None
    if missing:
        return probes.fixed(("error", "falta " + " e ".join(missing)))
    return probe()


def _on(value: str) -> Probe:
    return probes.fixed(("ok", value))


def _schedule_specs(s: Settings) -> list[CheckSpec]:
    area = "Agendamentos"
    notion_off = get_notion() is None
    nudge = (
        None
        if s.routine_nudge_time is None
        else probes.fixed(("degraded", "precisa do Notion"))
        if notion_off
        else _on(f"todo dia às {s.routine_nudge_time:%H:%M}")
    )
    alerts = (
        None
        if not s.block_alerts.strip()
        else _on(f"{len(get_block_alerts())} aviso(s) de bloco")
        if get_plans()
        else probes.fixed(("degraded", "precisa de BYTE_PLANS_DIR"))
    )
    return [
        CheckSpec(
            "schedule.briefing",
            "Resumo do dia",
            area,
            "BYTE_BRIEFING_TIME",
            None if s.briefing_time is None else _on(f"às {s.briefing_time:%H:%M}"),
        ),
        CheckSpec("schedule.nudge", "Cobrança da noite", area, "BYTE_ROUTINE_NUDGE_TIME", nudge),
        CheckSpec("schedule.blocks", "Aviso de blocos", area, "BYTE_BLOCK_ALERTS", alerts),
        CheckSpec(
            "schedule.weekly",
            "Relatório semanal",
            area,
            "BYTE_WEEKLY_REPORT",
            _on(f"às {w.at:%H:%M}") if (w := get_weekly_schedule()) else None,
        ),
    ]


@lru_cache
def get_diagnostics() -> Diagnostics:
    s = get_settings()
    clock = get_wall_clock()
    google = {
        "BYTE_GOOGLE_CLIENT_ID": s.google_client_id is not None,
        "BYTE_GOOGLE_CLIENT_SECRET": s.google_client_secret is not None,
        "BYTE_GOOGLE_REFRESH_TOKEN": s.google_refresh_token is not None,
    }
    google_hint = "scripts/google_login.py; " + ", ".join(google)
    model_problem = provider_problem(s, s.chat_provider) or provider_problem(s, s.live_provider)
    model = (
        probes.fixed(("error", model_problem.removeprefix("modelo indisponível: ")))
        if model_problem
        else _on(f"chat {s.chat_provider}, voz {s.live_provider}")
    )
    home, core, info = "Casa", "Núcleo", "Dados"
    specs = [
        CheckSpec(
            "model", "Modelo (chat e voz)", core, "BYTE_OPENAI_API_KEY / BYTE_GEMINI_API_KEY", model
        ),
        CheckSpec(
            "lights",
            "Luzes (Tuya)",
            home,
            "BYTE_TUYA_LIGHTS",
            probes.lights(get_light()) if s.tuya_lights else None,
        ),
        CheckSpec(
            "cameras.live",
            "Câmeras ao vivo (go2rtc)",
            home,
            "BYTE_GO2RTC_URL",
            probes.live_video(video) if (video := get_live_video()) else None,
        ),
        CheckSpec(
            "climate",
            "Ar-condicionado (ThinQ)",
            home,
            "BYTE_THINQ_ACCESS_SECRET",
            probes.climate(get_climate()) if s.thinq_access_secret else None,
        ),
        CheckSpec(
            "music",
            "Música (Spotify)",
            home,
            "scripts/spotify_login.py; BYTE_SPOTIFY_CLIENT_ID, BYTE_SPOTIFY_REFRESH_TOKEN",
            _gate(
                {
                    "BYTE_SPOTIFY_CLIENT_ID": s.spotify_client_id is not None,
                    "BYTE_SPOTIFY_REFRESH_TOKEN": s.spotify_refresh_token is not None,
                },
                lambda: probes.music(get_music()),
            ),
        ),
        CheckSpec(
            "calendar",
            "Google Agenda",
            "Agenda",
            google_hint,
            _gate(google, lambda: probes.calendar(get_calendar(), clock)),
        ),
        CheckSpec(
            "tasks",
            "Google Tasks",
            "Agenda",
            google_hint,
            _gate(google, lambda: probes.task_lists(get_lists())),
        ),
        CheckSpec(
            "notion",
            "Notion",
            "Agenda",
            "BYTE_NOTION_TOKEN, BYTE_NOTION_ROUTINE_PAGE, BYTE_NOTION_TASKS_DB",
            _gate(
                {
                    "BYTE_NOTION_TOKEN": s.notion_token is not None,
                    "BYTE_NOTION_ROUTINE_PAGE": bool(s.notion_routine_page),
                    "BYTE_NOTION_TASKS_DB": bool(s.notion_tasks_db),
                },
                lambda: probes.notion(_present(get_notion()), clock),
            ),
        ),
        CheckSpec(
            "finance",
            "FinFlow",
            info,
            "docs/jarvis/finflow.md; BYTE_FINFLOW_MCP_URL, BYTE_FINFLOW_MCP_TOKEN",
            _gate(
                {
                    "BYTE_FINFLOW_MCP_URL": s.finflow_mcp_url is not None,
                    "BYTE_FINFLOW_MCP_TOKEN": s.finflow_mcp_token is not None,
                },
                lambda: probes.finance(get_expenses(), clock),
            ),
        ),
        CheckSpec(
            "health",
            "Saúde",
            info,
            "docs/jarvis/saude.md; BYTE_SAUDE_URL, BYTE_SAUDE_PASSWORD",
            _gate(
                {
                    "BYTE_SAUDE_URL": bool(s.saude_url),
                    "BYTE_SAUDE_PASSWORD": s.saude_password is not None,
                },
                lambda: probes.health(_present(get_health())),
            ),
        ),
        CheckSpec(
            "weather",
            "Clima (Open-Meteo)",
            info,
            "extra 'weather' (aiohttp)",
            probes.weather(get_weather(), s.weather_home),
        ),
        CheckSpec(
            "holidays",
            "Feriados (BrasilAPI)",
            info,
            "extra 'weather' (aiohttp)",
            probes.holidays(get_holiday_calendar(), clock),
        ),
        CheckSpec(
            "parcels.tracker",
            "Rastreio (PacoteVício)",
            info,
            "BYTE_PACOTEVICIO_KEY; docs/jarvis/FEATURES.md",
            probes.parcel_tracker(tracker.status, clock)
            if (tracker := get_pacotevicio())
            else None,
        ),
        CheckSpec(
            "parcels.gmail",
            "E-mails de loja (Gmail)",
            info,
            "scripts/gmail_login.py; BYTE_GMAIL_REFRESH_TOKEN",
            # off without its own token: the client is the calendar's, already set up
            _gate(
                {
                    "BYTE_GOOGLE_CLIENT_ID": s.google_client_id is not None,
                    "BYTE_GOOGLE_CLIENT_SECRET": s.google_client_secret is not None,
                },
                lambda: probes.parcel_mail(_present(get_gmail_orders()).status, clock),
            )
            if s.gmail_refresh_token
            else None,
        ),
        CheckSpec(
            "parcels.phone",
            "Avisos das lojas (celular)",
            info,
            "app: ligar Repassar avisos de lojas; docs/jarvis/FEATURES.md",
            probes.parcel_phone(get_phone_notices().status, clock),
        ),
        CheckSpec(
            "parcels.links",
            "Rastreio por link",
            info,
            "modelo de chat; docs/jarvis/FEATURES.md",
            probes.parcel_links(links.unreadable) if (links := get_link_source()) else None,
        ),
        CheckSpec(
            "speech",
            "Voz dos lembretes",
            core,
            "BYTE_PIPER_MODEL, BYTE_SPEECH_PROVIDER",
            _speech_check(s),
            "sem voz: lembretes tocam só o bipe",
        ),
        CheckSpec(
            "push",
            "Notificação no celular",
            core,
            "docs/jarvis/push.md; secrets/firebase.json",
            _on("app Byte (Firebase)")
            if get_firebase() is not None
            else probes.fixed(("degraded", "chave do Firebase ilegível ou inválida"))
            if Path(s.firebase_key).is_file()
            else _on("ntfy")
            if s.ntfy_url
            else None,
        ),
        CheckSpec(
            "postgres",
            "Postgres (projetos)",
            core,
            "BYTE_DATABASE_URL",
            probes.knowledge(get_knowledge()) if s.database_url else None,
            "índice em memória",
        ),
        CheckSpec(
            "plans",
            "Planos do dia",
            "Agenda",
            "BYTE_PLANS_DIR",
            probes.plans_dir([Path(s.plans_dir) / rel for rel in PLAN_FILES.values()])
            if s.plans_dir
            else None,
        ),
        CheckSpec(
            "host",
            "Servidor da casa",
            core,
            "deploy/host-status; BYTE_HOST_STATUS_PATH",
            probes.host(host, clock) if (host := get_host_status()) else None,
        ),
        CheckSpec(
            "documents",
            "Documentos (Claude)",
            core,
            "deploy/docs-worker; BYTE_DOCS_DIR",
            probes.documents(docs, Path(s.docs_dir) / "inbox", clock)
            if (docs := get_documents()) and s.docs_dir
            else None,
        ),
        CheckSpec(
            "muse",
            "Muse (ponte)",
            core,
            "deploy/muse-bridge; BYTE_MUSE_QUEUE_PATH",
            probes.muse(queue) if (queue := get_muse_queue()) else None,
        ),
        *_schedule_specs(s),
    ]
    return Diagnostics(
        specs,
        config_issues=s.issues,
        runtime_issues=get_runtime_issues,
        clock=clock,
        monotonic=time.monotonic,
    )


@lru_cache
def get_anything() -> AnythingToKnow:
    """What Byte answers to "algo que eu deva saber?", most useful first: the tail is cut."""
    clock, desk, host = get_wall_clock(), get_notice_desk(), get_host_status()
    notices = HeldAndMissed(desk, get_reminder_store(), clock)
    broken = [broken_now(get_diagnostics(), clock, skip={"host"} if host else ())]
    if host is not None:
        broken.append(server_now(host, clock))
    rain = rain_today(get_weather(), get_weather_display().home, clock)
    return AnythingToKnow(
        [
            *broken,
            unless_muted(desk, BillDue.kind, _bills_section),
            unless_muted(desk, PARCEL_KIND, get_parcels().day_line),
            notices.read,
            unless_muted(desk, RunWeather.kind, rain),
            unless_muted(desk, HolidayEve.kind, holiday_ahead(get_holiday_calendar(), clock)),
        ],
        log=get_logger(),
        said=notices.said,
        phrases=get_phrases(),
    )


@lru_cache
def get_tools() -> Registry[Tool]:
    return build_tool_registry(
        get_light(),
        get_climate(),
        get_music(),
        get_calendar(),
        get_expenses(),
        wall_clock=get_wall_clock(),
        known=get_known_uris(),
        on_volume=get_ducker().note_volume,
        reminders=(get_reminder_store(), get_wall_clock()),
        knowledge=(get_knowledge(), embedder, names)
        if (names := get_project_names()) and (embedder := get_embedder()) is not None
        else None,
        session=get_project_session(),
        weather=(get_weather(), get_weather_display()),
        phone=get_phone_location(),
        lynus=get_lynus(),
        routine=(get_knowledge(), embedder) if (embedder := get_embedder()) is not None else None,
        notion=get_notion(),
        routine_writer=get_routine_writer(),
        memory=(get_memory_store(), get_wall_clock()),
        # a step gets a bit less than the whole call, so a slow one fails alone, not the scene
        scenes=(get_scenes(), get_logger(), get_settings().tool_timeout_seconds * 0.9),
        briefing=get_briefing(),
        lists=get_lists(),
        actions=(get_action_store(), get_wall_clock()),
        push=get_push(),
        health=get_health(),
        plans=get_plans(),
        weekly=get_weekly_report(),
        host_status=get_host_status(),
        diagnostics=get_diagnostics(),
        owner_filter=get_owner_filter(),
        notices=get_notice_desk(),
        questions=get_questions(),
        holidays=(get_holiday_calendar(), get_wall_clock()),
        anything=get_anything(),
        parcels=get_parcels(),
        focus=get_focus(),
        diary=(
            get_diary(),
            get_wall_clock(),
            get_logger(),
            # the in-memory stand-in forgets on restart: a task must not be left there
            None if isinstance(lists := get_lists(), InMemoryLists) else lists,
        ),
        documents=(store, get_week_data(), get_wall_clock())
        if (store := get_documents())
        else None,
        camera_hub=get_camera_hub(),
        camera_live=get_camera_live(),
        muse=get_muse_queue(),
    )


@lru_cache
def get_runner() -> ToolRunner:
    return ToolRunner(
        get_tools(),
        get_pending(),
        get_logger(),
        tool_timeout=get_settings().tool_timeout_seconds,
        on_success=get_habit_log().note,
    )


@lru_cache
def get_presence_actions() -> PresenceActions:
    # the settings, not the port: without ThinQ there is an in-memory air nobody has
    climate = get_climate() if get_settings().thinq_access_secret is not None else None
    return PresenceActions(
        get_wall_clock(),
        get_logger(),
        scenes=get_scenes(),
        runner=get_runner(),
        climate=climate,
        phone=get_push(),
    )


@lru_cache
def get_triggers() -> tuple[Trigger, ...]:
    """What Byte may bring up by itself; one whose source is not configured is not built.

    Called at boot: it also says who applies the answer to each question."""
    s = get_settings()
    questions, holidays = get_questions(), get_holiday_calendar()
    eve = HolidayEve(holidays, get_action_store(), questions)
    questions.register(eve.kind, eve.answer)
    offer = HabitOffer(
        get_habit_log(),
        get_action_store(),
        cast("ScheduleAction", get_tools().get("schedule_action")),
        questions,
        devices={"set_light": get_light().devices, "set_climate": get_climate().devices},
        clock=get_wall_clock(),
        log=get_logger(),
    )
    questions.register(offer.kind, offer.answer)
    triggers: list[Trigger] = [eve, offer]
    if (notion := get_notion()) is not None:
        study = BlockDone(notion, notion, questions, holidays)
        questions.register(study.kind, study.answer)
        triggers.append(study)
    run = next((a for a in get_block_alerts() if a.front == "corrida"), None)
    if run is not None and (plans := get_plans()) is not None:
        home = get_weather_display().home
        triggers.append(RunWeather(run, plans, get_weather(), home, holidays))
    if s.finflow_mcp_url is not None and s.finflow_mcp_token is not None:
        triggers.append(BillDue(get_expenses()))
    return tuple(triggers)


@lru_cache
def get_block_alert_runner() -> BlockAlerts | None:
    plans = get_plans()
    if plans is None or not (alerts := get_block_alerts()):
        return None
    return BlockAlerts(
        alerts,
        plans,
        get_reminder_store(),
        get_wall_clock(),
        get_logger(),
        scenes=get_scenes(),
        runner=get_runner(),
        holidays=get_holiday_calendar(),
    )


@lru_cache
def get_action_scheduler() -> ActionScheduler:
    return ActionScheduler(
        get_action_store(),
        get_runner(),  # the runner holds the registry, which only holds the store: no cycle
        get_wall_clock(),
        get_logger(),
        get_reminder_store() if get_settings().actions_announce else None,
        holidays=get_holiday_calendar(),
    )


@lru_cache
def get_openai() -> AsyncOpenAI:
    settings = get_settings()
    key = settings.openai_api_key
    assert key is not None  # callers check provider_problem first
    return AsyncOpenAI(api_key=key.get_secret_value(), timeout=settings.chat_timeout_seconds)


@lru_cache
def get_gemini() -> genai.Client:
    key = get_settings().gemini_api_key
    assert key is not None  # callers check provider_problem first
    from google import genai  # noqa: PLC0415 - optional extra

    return genai.Client(api_key=key.get_secret_value())


@lru_cache
def get_chat_model() -> ChatModelPort:
    settings = get_settings()
    if (problem := provider_problem(settings, settings.chat_provider)) is not None:
        return UnavailableChatModel(problem)

    def build() -> ChatModelPort:
        if settings.chat_provider == "gemini":
            from app.adapters.gemini.chat_model import (  # noqa: PLC0415 - optional extra
                GeminiChatModel,
            )

            return GeminiChatModel(
                get_gemini(), settings.gemini_chat_model, thinking=settings.gemini_thinking_level
            )
        return OpenAIChatModel(get_openai(), settings.chat_model)

    return _degrade("model", build, lambda: UnavailableChatModel("modelo indisponível"))


@lru_cache
def get_live_port() -> LiveSessionPort:
    settings = get_settings()
    if (problem := provider_problem(settings, settings.live_provider)) is not None:
        return UnavailableLive(problem)

    def build() -> LiveSessionPort:
        if settings.live_provider == "gemini":
            from app.adapters.gemini.live_session import (  # noqa: PLC0415 - optional extra
                GeminiLiveSessionAdapter,
            )

            return GeminiLiveSessionAdapter(
                get_gemini(), settings.gemini_live_model, voice=settings.gemini_voice
            )
        return OpenAILiveSessionAdapter(get_openai(), settings.live_model, vad=settings.live_vad)

    return _degrade("model", build, lambda: UnavailableLive("modelo indisponível"))


@lru_cache
def get_live_slot() -> LiveSlot:
    return LiveSlot()


def get_process_chat(  # noqa: PLR0917
    model: ChatModelPort = Depends(get_chat_model),
    store: ConversationStorePort = Depends(get_store),
    runner: ToolRunner = Depends(get_runner),
    pending: PendingActionStore = Depends(get_pending),
    log: LoggerPort = Depends(get_logger),
    settings: Settings = Depends(get_settings),
) -> ProcessChatMessage:
    return ProcessChatMessage(
        model,
        store,
        runner,
        pending,
        log,
        clock=get_wall_clock(),
        max_steps=settings.max_steps,
        history_limit=settings.history_limit,
        timeout_seconds=settings.chat_timeout_seconds,
        projects=get_project_names(),
        memory=get_memory_store(),
        memory_chars=settings.memory_prompt_chars,
        fast_path=settings.fast_path,
        scenes=get_scenes(),
        questions=get_questions(),
        phrases=get_phrases(),
        persona_path=Path(settings.persona_path),
    )


def get_run_live_session(  # noqa: PLR0917
    live: LiveSessionPort = Depends(get_live_port),
    store: ConversationStorePort = Depends(get_store),
    runner: ToolRunner = Depends(get_runner),
    pending: PendingActionStore = Depends(get_pending),
    log: LoggerPort = Depends(get_logger),
    ducker: MusicDucker = Depends(get_ducker),
    settings: Settings = Depends(get_settings),
) -> RunLiveSession:
    return RunLiveSession(
        live,
        store,
        runner,
        pending,
        log,
        now=time.monotonic,
        clock=get_wall_clock(),
        ducker=ducker,
        projects=get_project_names(),
        memory=get_memory_store(),
        memory_chars=settings.memory_prompt_chars,
        limits=LiveLimits(
            idle_seconds=settings.live_idle_seconds,
            max_seconds=settings.live_max_seconds,
            transcript_wait_seconds=settings.live_transcript_wait_seconds,
        ),
        questions=get_questions(),
        persona_path=Path(settings.persona_path),
    )
