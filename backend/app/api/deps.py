from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import time
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from fastapi import Depends
from openai import AsyncOpenAI

from app.adapters.files.file_plans import FilePlans
from app.adapters.files.json_actions import JsonActionStore
from app.adapters.files.json_conversation_store import JsonConversationStore
from app.adapters.files.json_device_grants import JsonDeviceGrantStore
from app.adapters.files.json_host_status import JsonHostStatus
from app.adapters.files.json_memory_store import JsonMemoryStore
from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_scenes import JsonScenes
from app.adapters.files.local_documents import LocalDocuments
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
from app.adapters.notion.notion_routine import NotionRoutine
from app.adapters.ntfy.ntfy_push import NtfyPush
from app.adapters.openai.chat_model import OpenAIChatModel
from app.adapters.openai.live_session import OpenAILiveSessionAdapter
from app.adapters.saude.saude_health import SaudeHealth
from app.api.live_slot import LiveSlot
from app.application.block_alerts import BlockAlerts
from app.application.briefing import Briefing, BriefingSchedule
from app.application.claude_bridge import ClaudeBridge
from app.application.device_auth import DeviceAuth
from app.application.knowledge_indexer import KnowledgeIndexer
from app.application.lynus import Lynus, LynusLimits
from app.application.music_ducker import MusicDucker
from app.application.pending_actions import PendingActionStore
from app.application.project_session import ProjectSession
from app.application.reminder_hub import ReminderHub
from app.application.routine_sync import RoutineSync
from app.application.scheduled_actions import ActionScheduler
from app.application.today import TodayTimeline
from app.application.tool_runner import ToolRunner
from app.application.tools.agenda import NOTION_DOC, ROUTINE
from app.application.tools.catalog import build_tool_registry
from app.application.tools.lists import lists_briefing
from app.application.tools.music import KnownUris
from app.application.use_cases.process_chat_message import ProcessChatMessage
from app.application.use_cases.run_live_session import LiveLimits, RunLiveSession
from app.application.weather_display import WeatherDisplay
from app.application.weekly_report import WeeklyReport
from app.config import Settings, load_settings
from app.domain.briefing import bills_line
from app.domain.exceptions import ConfigError, SpeechError
from app.domain.plans import BlockAlert, parse_block_alerts
from app.domain.projects import Project
from app.domain.weekly import WeeklySchedule, parse_weekly_report

if TYPE_CHECKING:
    from collections.abc import Callable

    from google import genai

    from app.application.registry import Registry
    from app.application.tool import Tool
    from app.ports.actions import ActionStorePort
    from app.ports.calendar import CalendarPort
    from app.ports.chat_model import ChatModelPort
    from app.ports.climate import ClimatePort
    from app.ports.conversation_store import ConversationStorePort
    from app.ports.embedder import EmbedderPort
    from app.ports.expenses import ExpensesPort
    from app.ports.health import HealthPort
    from app.ports.host_status import HostStatusPort
    from app.ports.knowledge import KnowledgeStorePort
    from app.ports.light import LightPort
    from app.ports.lists import TaskListsPort
    from app.ports.live_session import LiveSessionPort
    from app.ports.logger import LoggerPort
    from app.ports.memory import MemoryStorePort
    from app.ports.music import MusicPort
    from app.ports.plans import PlansPort
    from app.ports.reminders import ReminderStorePort
    from app.ports.routine_writer import RoutineWriterPort
    from app.ports.scenes import ScenesPort
    from app.ports.speech import SpeechPort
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
def get_store() -> ConversationStorePort:
    settings = get_settings()
    if settings.conversations_path in ("", "memory"):
        return InMemoryConversationStore(settings.max_conversations)
    return JsonConversationStore(
        Path(settings.conversations_path),
        settings.max_conversations,
        max(settings.history_limit, 50),
        get_logger(),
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
    from app.adapters.tuya.tuya_light import (  # noqa: PLC0415 - optional extra
        TuyaLight,
        TuyaLightDevice,
    )

    return TuyaLight(
        {
            name: TuyaLightDevice(s.device_id, s.address, s.local_key.get_secret_value(), s.version)
            for name, s in lights.items()
        }
    )


@lru_cache
def get_climate() -> ClimatePort:
    settings = get_settings()
    if settings.thinq_access_secret is None:
        return InMemoryClimate()
    from app.adapters.thinq.thinq_climate import ThinQClimate  # noqa: PLC0415 - optional extra

    return ThinQClimate(
        settings.thinq_access_secret.get_secret_value(),
        settings.thinq_country,
        settings.thinq_client_id,
    )


@lru_cache
def get_music() -> MusicPort:
    settings = get_settings()
    if settings.spotify_client_id is None or settings.spotify_refresh_token is None:
        return InMemoryMusic()
    from app.adapters.spotify.spotify_music import SpotifyMusic  # noqa: PLC0415 - optional extra

    return SpotifyMusic(
        settings.spotify_client_id,
        settings.spotify_refresh_token.get_secret_value(),
        settings.spotify_device,
    )


@lru_cache
def get_calendar() -> CalendarPort:
    s = get_settings()
    if (
        s.google_client_id is None
        or s.google_client_secret is None
        or s.google_refresh_token is None
    ):
        return InMemoryCalendar()
    from app.adapters.google.google_calendar import GoogleCalendar  # noqa: PLC0415 - optional extra

    return GoogleCalendar(
        s.google_client_id,
        s.google_client_secret.get_secret_value(),
        s.google_refresh_token.get_secret_value(),
        s.google_calendar_id,
        ZoneInfo(s.timezone),
    )


@lru_cache
def get_lists() -> TaskListsPort:
    s = get_settings()
    if (
        s.google_client_id is None
        or s.google_client_secret is None
        or s.google_refresh_token is None
    ):
        return InMemoryLists()
    from app.adapters.google.google_tasks import GoogleTasks  # noqa: PLC0415 - optional extra

    return GoogleTasks(
        s.google_client_id,
        s.google_client_secret.get_secret_value(),
        s.google_refresh_token.get_secret_value(),
    )


@lru_cache
def get_expenses() -> ExpensesPort:
    s = get_settings()
    if s.finflow_mcp_url is None or s.finflow_mcp_token is None:
        return InMemoryExpenses()
    try:
        from app.adapters.finflow.client import FinFlowClient  # noqa: PLC0415 - optional extra
        from app.adapters.finflow.finflow_finance import FinFlowFinance  # noqa: PLC0415
    except ImportError:
        get_logger().warning("finance.unavailable", reason="no_mcp_extra")
        return InMemoryExpenses()
    client = FinFlowClient(
        s.finflow_mcp_url, s.finflow_mcp_token.get_secret_value(), s.finflow_timeout
    )
    return FinFlowFinance(client.call)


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
def get_scenes() -> ScenesPort:
    return JsonScenes(Path(get_settings().scenes_path))


@lru_cache
def get_device_auth() -> DeviceAuth:
    # no settings on purpose: a bad token must get a 401 even before the config is readable
    return DeviceAuth(JsonDeviceGrantStore(Path("data/devices.json")), lambda: datetime.now(UTC))


@lru_cache
def get_speech() -> SpeechPort:
    model = get_settings().piper_model
    if model is None:
        return SilentSpeech()
    from app.adapters.piper.piper_speech import PiperSpeech  # noqa: PLC0415 - optional extra

    try:
        return PiperSpeech(model)
    except SpeechError:
        # a voice file left behind must not stop the boot: reminders still arrive as a beep
        get_logger().warning("speech.unavailable", reason="piper_load_failed")
        return SilentSpeech()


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
def get_push() -> NtfyPush | None:
    """The owner's phone through self-hosted ntfy; off without the URL."""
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
def get_reminder_hub() -> ReminderHub:
    return ReminderHub(
        get_reminder_store(),
        get_speech(),
        get_calendar(),
        get_logger(),
        phone=get_push(),
        push_after=timedelta(seconds=get_settings().push_after_seconds),
    )


@lru_cache
def get_notify_slot() -> LiveSlot:
    return LiveSlot()


@lru_cache
def get_known_uris() -> KnownUris:
    return KnownUris()


@lru_cache
def get_ducker() -> MusicDucker:
    return MusicDucker(get_music(), get_logger(), get_settings().live_duck_percent)


def get_project_names() -> tuple[str, ...]:
    return tuple(p.name for p in get_settings().project_list())


@lru_cache
def get_embedder() -> EmbedderPort:
    s = get_settings()
    try:
        from app.adapters.fastembed.embedder import FastEmbedder  # noqa: PLC0415 - optional extra
    except ImportError as exc:
        raise ConfigError("BYTE_PROJECTS needs the 'embed' extra (fastembed)") from exc
    return FastEmbedder(s.embedding_model, s.embedding_cache)


@lru_cache
def get_knowledge() -> KnowledgeStorePort:
    url = get_settings().database_url
    if url is None:
        return InMemoryKnowledge()
    from app.adapters.postgres.knowledge_store import (  # noqa: PLC0415 - optional extra
        PostgresKnowledge,
    )

    return PostgresKnowledge(url.get_secret_value())


@lru_cache
def routine_indexed() -> bool:
    """The routine rides on the project index; without the embed extra there is no routine."""
    try:
        get_embedder()
    except ConfigError:
        get_logger().warning("routine.unavailable", reason="no_embedder")
        return False
    return True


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
    if not projects:
        return None
    return KnowledgeIndexer(
        projects, LocalDocuments(), get_embedder(), get_knowledge(), get_logger()
    )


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


@lru_cache
def get_claude_bridge() -> ClaudeBridge:
    return ClaudeBridge(get_settings().claude_hook_url, get_logger())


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
    from app.adapters.gemini.chat_model import GeminiChatModel  # noqa: PLC0415 - optional extra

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
    )


@lru_cache
def get_terminal_slot() -> LiveSlot:
    return LiveSlot()


@lru_cache
def get_panel_slot() -> LiveSlot:
    return LiveSlot()


@lru_cache
def get_weather() -> WeatherPort:
    try:
        from app.adapters.openmeteo.open_meteo_weather import (  # noqa: PLC0415 - optional extra
            OpenMeteoWeather,
        )
    except ImportError as exc:
        raise ConfigError("weather needs the 'weather' extra (aiohttp)") from exc
    return OpenMeteoWeather()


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
        [lambda: lists_briefing(get_lists()), _bills_section],
        owner=s.owner_name,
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
    )


@lru_cache
def get_weekly_report() -> WeeklyReport:
    return WeeklyReport(get_notion(), get_expenses(), get_wall_clock())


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
        knowledge=(get_knowledge(), get_embedder(), names)
        if (names := get_project_names())
        else None,
        session=get_project_session(),
        weather=(get_weather(), get_weather_display()),
        lynus=get_lynus(),
        routine=(get_knowledge(), get_embedder()) if routine_indexed() else None,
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
    )


@lru_cache
def get_runner() -> ToolRunner:
    return ToolRunner(
        get_tools(),
        get_pending(),
        get_logger(),
        tool_timeout=get_settings().tool_timeout_seconds,
    )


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
    )


@lru_cache
def get_action_scheduler() -> ActionScheduler:
    return ActionScheduler(
        get_action_store(),
        get_runner(),  # the runner holds the registry, which only holds the store: no cycle
        get_wall_clock(),
        get_logger(),
        get_reminder_store() if get_settings().actions_announce else None,
    )


@lru_cache
def get_openai() -> AsyncOpenAI:
    settings = get_settings()
    assert settings.openai_api_key is not None  # Settings refuses to boot without it
    return AsyncOpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        timeout=settings.chat_timeout_seconds,
    )


@lru_cache
def get_gemini() -> genai.Client:
    settings = get_settings()
    assert settings.gemini_api_key is not None  # Settings refuses to boot without it
    from google import genai  # noqa: PLC0415 - optional extra

    return genai.Client(api_key=settings.gemini_api_key.get_secret_value())


@lru_cache
def get_chat_model() -> ChatModelPort:
    settings = get_settings()
    if settings.chat_provider == "gemini":
        from app.adapters.gemini.chat_model import GeminiChatModel  # noqa: PLC0415 - optional extra

        return GeminiChatModel(
            get_gemini(), settings.gemini_chat_model, thinking=settings.gemini_thinking_level
        )
    return OpenAIChatModel(get_openai(), settings.chat_model)


@lru_cache
def get_live_port() -> LiveSessionPort:
    settings = get_settings()
    if settings.live_provider == "gemini":
        from app.adapters.gemini.live_session import (  # noqa: PLC0415 - optional extra
            GeminiLiveSessionAdapter,
        )

        return GeminiLiveSessionAdapter(
            get_gemini(), settings.gemini_live_model, voice=settings.gemini_voice
        )
    return OpenAILiveSessionAdapter(get_openai(), settings.live_model, vad=settings.live_vad)


@lru_cache
def get_live_slot() -> LiveSlot:
    return LiveSlot()


def get_process_chat(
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
    )


def get_run_live_session(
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
    )
