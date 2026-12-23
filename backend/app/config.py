from __future__ import annotations

import json
import re
from datetime import time  # noqa: TC003 - pydantic reads the annotation at runtime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, PrivateAttr, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.domain.diagnostics import ConfigIssue
from app.domain.exceptions import ConfigError
from app.domain.notices import parse_window
from app.domain.plans import parse_block_alerts
from app.domain.projects import PROJECT_NAME_PATTERN, Project, is_inside
from app.domain.weekly import parse_weekly_report

MIN_TOKEN_LENGTH = 32
# Only the token may stop the boot: it is the one guard of a service that drives devices.
CRITICAL_FIELDS = frozenset({"api_token"})


class TuyaLightSettings(BaseModel):
    device_id: str
    address: str
    local_key: SecretStr
    version: float = 3.3


class CameraSettings(BaseModel):
    name: str
    host: str
    onvif_port: int = 8899
    user: str = ""
    password: SecretStr = SecretStr("")


class ProjectSettings(BaseModel):
    path: str
    docs: list[str] = ["CLAUDE.md"]

    @field_validator("docs")
    @classmethod
    def _docs_stay_inside(cls, value: list[str]) -> list[str]:
        if not all(is_inside(doc) for doc in value):
            raise ValueError("docs must be relative paths inside the project")
        return value


class Settings(BaseSettings):
    app_name: str = "byte"
    web: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    timezone: str = "America/Sao_Paulo"  # the owner's wall clock: prompts, reminders, calendar
    api_token: SecretStr
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    chat_provider: Literal["openai", "gemini"] = "openai"
    chat_model: str = "gpt-4.1-mini"
    gemini_chat_model: str = "gemini-3.1-flash-lite"
    # Thinking is billed as output and buys nothing for tool calls; Pro models reject "minimal".
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "minimal"
    chat_timeout_seconds: float = 30.0
    tool_timeout_seconds: float = 10.0
    max_steps: int = 6
    history_limit: int = 20
    max_conversations: int = 50
    live_provider: Literal["openai", "gemini"] = "openai"
    live_model: str = "gpt-realtime-2.1-mini"
    gemini_live_model: str = "gemini-3.1-flash-live-preview"
    gemini_voice: str = "Charon"
    live_vad: Literal["server_vad", "semantic_vad"] = "server_vad"
    live_idle_seconds: float = 30.0
    live_max_seconds: float = 600.0
    live_transcript_wait_seconds: float = 2.0
    live_pace_factor: float = 0.9
    live_max_frame_bytes: int = 65536
    live_duck_percent: int = Field(default=20, ge=0, le=100)  # 100 = never lower the music
    # Real devices. Leave a group unset and Byte runs against the in-memory adapter instead.
    thinq_access_secret: SecretStr | None = None
    thinq_country: str = "BR"
    thinq_client_id: str = "byte-thinq-client"
    tuya_lights: Annotated[dict[str, TuyaLightSettings], NoDecode] = {}
    spotify_client_id: str | None = None
    spotify_refresh_token: SecretStr | None = None
    spotify_device: str = ""
    # Google Calendar (scripts/google_login.py writes the refresh token). Unset: in-memory.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_refresh_token: SecretStr | None = None
    google_calendar_id: str = "primary"
    # A second, mail-read-only login with the same client (scripts/gmail_login.py): the store
    # order e-mails of the parcels list. Unset: no mail is read.
    gmail_refresh_token: SecretStr | None = None
    # Money through FinFlow's MCP server (docs/jarvis/finflow.md). Unset: in-memory.
    finflow_mcp_url: str | None = None
    finflow_mcp_token: SecretStr | None = None
    finflow_timeout: float = Field(default=8.0, gt=0)
    # Reminders: kept in a JSON file; spoken with a local Piper voice (.onnx), beep-only if unset.
    reminders_path: str = "data/reminders.json"
    parcels_path: str = "data/parcels.json"
    pacotevicio_key: SecretStr | None = None  # follows tracking codes; unset: no source
    muse_queue_path: str = ""  # SQLite file shared with the Muse bridge; empty = in memory
    muse_history_path: str = "data/muse-history.json"
    # Transcripts survive restarts here; "memory" = in-memory only (empty env is ignored).
    conversations_path: str = "data/conversations.json"
    actions_path: str = "data/actions.json"  # scheduled device actions
    actions_announce: bool = False  # say "<label>, como pedido" when one fires
    memory_path: str = "data/memory.json"  # facts about the owner, put in every prompt
    memory_prompt_chars: int = Field(default=1500, gt=0)
    fast_path: bool = True  # short obvious commands skip the model
    scenes_path: str = "data/scenes.json"  # named device presets, read on every call
    persona_path: str = "data/persona.md"  # the owner's taste in tone, put in every prompt
    state_dir: str = "data/state"  # small values that survive a restart, one JSON file each
    diary_dir: str = "data/diary"  # the owner's diary, one private JSON file per month
    # Byte holds what it would say on its own in this local window ("22:00-07:00"); empty: never.
    quiet_hours: str = ""
    routine_path: str = "data/rotina.md"  # the owner's routine, Markdown, in the vector index
    # Notion (the weekly planning), copied next to the routine as rotina-notion.md. Needs an
    # internal integration token shared with the Rotina page. Unset: no copy.
    notion_token: SecretStr | None = None
    notion_routine_page: str = ""
    notion_tasks_db: str = ""
    notion_sync_hours: float = Field(default=6.0, gt=0)
    # Spoken at this local time if tasks are still Planejada today ("21:45"); unset: off.
    routine_nudge_time: time | None = None
    # Day-by-day plans (Go, running) kept as Markdown in this folder; unset or missing: off.
    plans_dir: str = ""
    docs_dir: str = ""  # documents Claude writes on the host; unset: no create_document
    # Spoken before a block: "go@18:55@0-4,corrida@17:55@0,2,4" (front@HH:MM@weekdays).
    block_alerts: str = ""
    # Daily briefing spoken through the reminder pipeline at this local time ("07:30"); unset: off.
    owner_name: str = ""
    briefing_time: time | None = None
    briefing_days: str = "0,1,2,3,4,5,6"  # Monday = 0
    # Spoken weekly report: weekday@HH:MM (Sunday = 6, "6@15:45"); empty: off.
    weekly_report: str = ""
    piper_model: str | None = None
    # "gemini": reminders in the live conversation's voice (gemini_voice), paid per use and kept
    # on disk for 7 days; Piper speaks whenever it is slow or fails, and always for alarms.
    speech_provider: Literal["piper", "gemini"] = "piper"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    speech_cache_dir: str = "data/speech"
    # Phone notifications through a self-hosted ntfy (docs/jarvis/ntfy.md); unset URL: off.
    ntfy_url: str | None = None
    ntfy_token: SecretStr | None = None
    # Notifications in the Byte app through Firebase (docs/jarvis/push.md): on once this
    # service-account key exists (mounted read-only from the repo's secrets/); it replaces ntfy.
    firebase_key: str = "secrets/firebase.json"
    phone_tokens_path: str = "data/phone-tokens.json"
    push_after_seconds: float = Field(default=60.0, ge=0)
    # Saúde app (docs/jarvis/saude.md): exam results, read only. Unset URL: no health tools.
    saude_url: str | None = None
    saude_password: SecretStr | None = None
    # Host status snapshot (deploy/host-status, docs/jarvis/FEATURES.md); unset: off.
    host_status_path: str | None = None
    # Weather (Spec 6): the home city, "Cidade, UF". Open-Meteo needs no key.
    weather_home: str = "Goiânia, GO"
    # Projects (Spec 4): name -> folder + Markdown docs to index. Empty: the feature is off.
    projects: Annotated[dict[str, ProjectSettings], NoDecode] = {}
    cameras: Annotated[list[CameraSettings], NoDecode] = []
    go2rtc_url: str | None = None  # http://go2rtc:1984; unset: no live camera view
    database_url: SecretStr | None = None  # postgresql+asyncpg://...; unset: in-memory index
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_cache: str = "data/models"
    knowledge_scan_seconds: float = Field(default=300.0, gt=0)
    claude_command: str = "claude"
    # Lynus (Spec 5): drives Claude Code on its own. Needs the Gemini key and the terminal.
    claude_hook_url: str = "http://127.0.0.1:8000/api/v1/claude/hooks"
    claude_hooks_path: str = "data/claude-hooks.json"
    lynus_model: str = "gemini-3.1-pro-preview"
    lynus_thinking: Literal["low", "medium", "high"] = "medium"  # Pro rejects "minimal"
    lynus_max_turns: int = Field(default=40, ge=1, le=500)
    lynus_turn_minutes: float = Field(default=30.0, gt=0, le=240)

    model_config = SettingsConfigDict(
        env_prefix="BYTE_",
        env_file=("../.env", ".env"),  # compose keeps .env at the repo root; later wins
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    _issues: tuple[ConfigIssue, ...] = PrivateAttr(default=())

    @property
    def issues(self) -> tuple[ConfigIssue, ...]:
        return self._issues

    def with_issues(self, issues: tuple[ConfigIssue, ...]) -> Settings:
        self._issues = issues
        return self

    @field_validator("tuya_lights", "projects", "cameras", mode="before")
    @classmethod
    def _json_object(cls, value: object) -> object:
        # NoDecode: a malformed JSON value must be a field error, not a crash before validation
        return json.loads(value) if isinstance(value, str) else value

    @field_validator("api_token")
    @classmethod
    def _token_is_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_TOKEN_LENGTH:
            raise ValueError(f"must be at least {MIN_TOKEN_LENGTH} characters")
        return value

    @field_validator("briefing_days")
    @classmethod
    def _briefing_days_are_weekdays(cls, value: str) -> str:
        if not all(d.strip() in tuple("0123456") for d in value.split(",")):
            raise ValueError("must be weekday numbers 0-6, comma separated")
        return value

    @field_validator("block_alerts")
    @classmethod
    def _block_alerts_parse(cls, value: str) -> str:
        try:
            parse_block_alerts(value)
        except ConfigError as exc:
            raise ValueError("expected front@HH:MM@weekdays") from exc
        return value

    @field_validator("weekly_report")
    @classmethod
    def _weekly_report_parses(cls, value: str) -> str:
        try:
            parse_weekly_report(value)
        except ConfigError as exc:
            raise ValueError("expected weekday@HH:MM") from exc
        return value

    @field_validator("quiet_hours")
    @classmethod
    def _quiet_hours_parse(cls, value: str) -> str:
        try:
            parse_window(value)
        except ConfigError as exc:
            raise ValueError("expected HH:MM-HH:MM") from exc
        return value

    def quiet_window(self) -> tuple[time, time] | None:
        return parse_window(self.quiet_hours)

    def briefing_day_set(self) -> frozenset[int]:
        return frozenset(int(d) for d in self.briefing_days.split(","))

    @field_validator("projects")
    @classmethod
    def _project_names_are_keys(
        cls, value: dict[str, ProjectSettings]
    ) -> dict[str, ProjectSettings]:
        for name in value:
            if not re.fullmatch(PROJECT_NAME_PATTERN, name):
                raise ValueError("project names must match " + PROJECT_NAME_PATTERN)
        return value

    def camera_list(self) -> tuple[CameraSettings, ...]:
        return tuple(self.cameras)

    def project_list(self) -> tuple[Project, ...]:
        return tuple(
            Project(name, s.path, tuple(s.docs)) for name, s in sorted(self.projects.items())
        )

    @field_validator("timezone")
    @classmethod
    def _timezone_exists(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("unknown time zone") from exc
        return value

    @field_validator("openai_api_key")
    @classmethod
    def _key_is_not_empty(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            raise ValueError("must not be empty")
        return value


def provider_problem(settings: Settings, provider: str) -> str | None:
    """Why a provider cannot be used (missing key), or None. Names the variable, never a value."""
    if provider == "openai" and settings.openai_api_key is None:
        return "modelo indisponível: falta BYTE_OPENAI_API_KEY"
    if provider == "gemini" and settings.gemini_api_key is None:
        return "modelo indisponível: falta BYTE_GEMINI_API_KEY"
    return None


def _bad_fields(exc: ValidationError) -> dict[str, str]:
    fields: dict[str, str] = {}
    for err in exc.errors(include_input=False, include_url=False):
        if err["loc"]:
            fields.setdefault(str(err["loc"][0]), err["msg"])
    return fields


def load_settings() -> Settings:
    """Build Settings. Only a bad `api_token` raises ConfigError; any other invalid field falls
    back to its default and is listed in `Settings.issues` (names and messages, never values)."""
    overrides: dict[str, Any] = {}
    issues: list[ConfigIssue] = []
    while True:
        try:
            settings = Settings(**overrides)  # pyright: ignore[reportCallIssue]
            break
        except ValidationError as exc:
            bad = _bad_fields(exc)
            fatal = CRITICAL_FIELDS & bad.keys() or not bad or bad.keys() <= overrides.keys()
            if fatal:
                problems = ", ".join(f"{name}: {msg}" for name, msg in bad.items())
                raise ConfigError(f"invalid settings ({problems or 'unknown'})") from exc
            for name, message in bad.items():
                overrides[name] = Settings.model_fields[name].get_default(call_default_factory=True)
                issues.append(ConfigIssue(name, f"BYTE_{name.upper()}", message))
    return settings.with_issues(tuple(issues))
