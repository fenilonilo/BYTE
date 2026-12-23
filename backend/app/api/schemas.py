from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.domain.actions import Repeat as ActionRepeat
from app.domain.climate import ClimateMode, FanSpeed
from app.domain.light import LightMode
from app.domain.mood import Mood
from app.domain.music import MediaKind, Repeat, Skip
from app.domain.parcels import ParcelStatus
from app.domain.reminders import ReminderKind
from app.domain.weather import Condition

MAX_CONTENT_CHARS = 4000


class RefreshSchema(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=200)


class TokenPairSchema(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int


class IncomingMessageSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)
    segment: str = "auto"
    conversation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    client: Literal["panel", "api"] = "api"


class PendingConfirmationSchema(BaseModel):
    summary: str


class MessageSchema(BaseModel):
    id: str
    role: str
    content: str
    conversation_id: str
    pending_confirmation: PendingConfirmationSchema | None = None


class LiveStartSchema(BaseModel):
    """First frame a live client sends."""

    model_config = ConfigDict(str_strip_whitespace=True)

    type: Literal["start"]
    segment: str = "auto"
    conversation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    # routing, not security: every client holds the same owner token
    client: Literal["panel", "api"] = "api"


# --- web control panel -----------------------------------------------------------------------


class _Body(BaseModel):
    """Request body: unknown fields are rejected, so no raw id can sneak in."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ColorSchema(_View):
    hue: int
    saturation: int
    brightness: int


class LightSchema(_View):
    name: str = ""  # filled by the router: the port state does not carry it
    available: bool = True  # False: unreachable now, the other fields are placeholders
    power: bool
    mode: LightMode
    brightness: int
    color_temperature: int
    color: ColorSchema
    timer_seconds: int
    do_not_disturb: bool


class LightsSchema(BaseModel):
    lights: list[LightSchema]


class ClimateSchema(_View):
    name: str = ""  # filled by the router
    available: bool = True  # False: unreachable now, the other fields are placeholders
    power: bool
    mode: ClimateMode
    target_temperature: float
    current_temperature: float
    fan_speed: FanSpeed
    swing: bool
    power_save: bool
    display_light: bool
    has_error: bool


class ClimatesSchema(BaseModel):
    climates: list[ClimateSchema]


class MusicItemSchema(_View):
    uri: str
    name: str
    kind: MediaKind
    artist: str


class MusicItemsSchema(BaseModel):
    items: list[MusicItemSchema]


class MusicDeviceSchema(_View):
    name: str
    active: bool
    volume: int | None


class MusicDevicesSchema(BaseModel):
    devices: list[MusicDeviceSchema]
    default: str | None


class MusicSchema(_View):
    playing: bool
    item: MusicItemSchema | None
    progress_ms: int
    duration_ms: int
    volume: int
    shuffle: bool
    repeat: Repeat
    device: str


class EventSchema(_View):
    id: str
    title: str
    start: dt.datetime
    duration_minutes: int


class EventsSchema(BaseModel):
    events: list[EventSchema]


class ExpenseSchema(BaseModel):
    amount_cents: int
    category: str
    description: str
    date: dt.date


class ExpensesSchema(BaseModel):
    expenses: list[ExpenseSchema]
    total_cents: int


class CategoryTotalSchema(BaseModel):
    category: str
    cents: int


class FinanceSummarySchema(BaseModel):
    income_cents: int
    expense_cents: int
    balance_cents: int
    pending_count: int
    top: list[CategoryTotalSchema]


class BillSchema(BaseModel):
    id: str
    description: str
    amount_cents: int
    due: dt.date


class BillsSchema(BaseModel):
    bills: list[BillSchema]


class CardSchema(BaseModel):
    name: str
    invoice_cents: int
    due: dt.date | None
    used_pct: float | None


class CardsSchema(BaseModel):
    cards: list[CardSchema]


class ExamAlertSchema(BaseModel):
    name: str
    value: float
    unit: str
    ref_min: float | None
    ref_max: float | None
    day: dt.date
    flag: str


class ExamAlertsSchema(BaseModel):
    items: list[ExamAlertSchema]


class ReminderSchema(_View):
    id: str
    text: str
    at: dt.datetime
    kind: ReminderKind


class ScheduledActionSchema(_View):
    id: str
    tool: str
    label: str
    at: dt.datetime
    repeat: ActionRepeat


class ScheduledActionsSchema(BaseModel):
    actions: list[ScheduledActionSchema]


class BriefingSchema(BaseModel):
    text: str


class ServerSchema(BaseModel):
    ok: bool
    summary: str
    problems: list[str]


class StatusSchema(BaseModel):
    mood: Mood
    focus_until: str | None  # ISO 8601 with offset; screens count down by themselves
    attention: str | None


class VoiceMessageSchema(BaseModel):
    id: str


class SpeakerSchema(BaseModel):
    linked: bool  # the voice client on the server is connected and can set its speaker
    volume: int | None


class SpeakerVolumeSchema(_Body):
    volume: int = Field(ge=0, le=100)


class OwnerOnlySchema(BaseModel):
    linked: bool  # the voice client on the server is connected
    on: bool  # only the owner's voice wakes Byte
    ready: bool  # the voice client has a model trained on the owner's voice


class OwnerOnlyRequestSchema(_Body):
    on: StrictBool


class PhoneTokenSchema(_Body):
    token: str = Field(min_length=1, max_length=4096, pattern=r"^[A-Za-z0-9:_\-]+$")


class PhoneLocationSchema(_Body):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    name: str = Field("", max_length=80)
    region: str = Field("", max_length=80)
    country: str = Field("", max_length=80)
    address: str = Field("", max_length=200)


class PresenceReportSchema(_Body):
    state: Literal["home", "away"]


class PresenceSchema(BaseModel):
    state: Literal["home", "away", "unknown"]
    since: dt.datetime | None


class NoticeSchema(BaseModel):
    id: str
    title: str
    body: str
    priority: str
    link: str | None


class RemindersSchema(BaseModel):
    reminders: list[ReminderSchema]


class MemorySchema(_View):
    id: str
    text: str
    created_at: dt.datetime


class MemoriesSchema(BaseModel):
    memories: list[MemorySchema]


class DiaryEntrySchema(_View):
    id: str
    at: dt.datetime
    text: str
    summary: str


class DiarySchema(BaseModel):
    entries: list[DiaryEntrySchema]


class ScenesSchema(BaseModel):
    scenes: list[str]


class ListItemSchema(_View):
    id: str
    title: str


class TaskListSchema(BaseModel):
    title: str
    items: list[ListItemSchema]


class ListsSchema(BaseModel):
    lists: list[TaskListSchema]


class ListItemsCreateSchema(_Body):
    items: str = Field(min_length=1, max_length=500)


class StateSchema(BaseModel):
    lights: list[LightSchema] | None
    climates: list[ClimateSchema] | None
    music: MusicSchema | None
    pending_confirmation: PendingConfirmationSchema | None
    errors: list[str]


class ActionSchema(BaseModel):
    status: Literal["done", "pending_confirmation", "cancelled"]
    message: str = ""
    pending_confirmation: PendingConfirmationSchema | None = None


class LightPatchSchema(_Body):
    power: bool | None = None
    brightness: int | None = Field(default=None, ge=1, le=100)
    color_temperature: int | None = Field(default=None, ge=0, le=100)
    hue: int | None = Field(default=None, ge=0, le=360)
    saturation: int | None = Field(default=None, ge=0, le=100)
    timer_minutes: int | None = Field(default=None, ge=0, le=1440)
    do_not_disturb: bool | None = None


class ClimatePatchSchema(_Body):
    power: bool | None = None
    mode: ClimateMode | None = None
    target_temperature: float | None = Field(default=None, ge=18, le=30)
    fan_speed: FanSpeed | None = None
    swing: bool | None = None
    power_save: bool | None = None


class MusicPlaySchema(_Body):
    uri: str | None = Field(default=None, min_length=1, max_length=200)
    device: str | None = Field(default=None, min_length=1, max_length=64)


class MusicDeviceSelectSchema(_Body):
    name: str = Field(min_length=1, max_length=64)


class MusicControlSchema(_Body):
    paused: bool | None = None
    volume: int | None = Field(default=None, ge=0, le=100)
    shuffle: bool | None = None
    repeat: Repeat | None = None
    skip: Skip | None = None


class EventCreateSchema(_Body):
    title: str = Field(min_length=1, max_length=200)
    start: dt.datetime
    duration_minutes: int = Field(gt=0, le=1440)


class ExpenseCreateSchema(_Body):
    amount_cents: int = Field(gt=0)
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=200)
    date: dt.date


class ReminderCreateSchema(_Body):
    text: str = Field(min_length=1, max_length=200)
    at: dt.datetime
    kind: ReminderKind


class ConfirmSchema(_Body):
    approve: bool


class PlaceSchema(_View):
    name: str
    region: str
    country: str
    label: str


class CurrentWeatherSchema(_View):
    temperature: float
    feels_like: float
    humidity: int
    wind_kmh: float
    condition: Condition
    raining: bool
    is_day: bool


class HourSchema(_View):
    time: dt.datetime
    temperature: float
    rain_chance: int
    condition: Condition
    is_day: bool


class DaySchema(_View):
    day: dt.date
    condition: Condition
    low: float
    high: float
    rain_chance: int


class WeatherForecastSchema(_View):
    place: PlaceSchema
    current: CurrentWeatherSchema
    hours: list[HourSchema]
    days: list[DaySchema]


class WeatherSchema(BaseModel):
    is_home: bool
    home: PlaceSchema | None
    forecast: WeatherForecastSchema | None
    home_now: CurrentWeatherSchema | None
    errors: list[str]  # "forecast" and/or "home"


class ClaudeHookSchema(BaseModel):
    """Claude Code's hook JSON: only the fields Byte reads, the rest is ignored."""

    model_config = ConfigDict(extra="ignore")

    hook_event_name: str
    tool_name: str | None = None
    tool_input: dict[str, object] | None = None
    last_assistant_message: str | None = None


class LynusMessageSchema(_Body):
    content: str = Field(min_length=1, max_length=MAX_CONTENT_CHARS)


class LynusNoteSchema(_View):
    role: Literal["owner", "lynus", "claude", "system"]
    text: str
    at: dt.datetime


class LynusViewSchema(_View):
    phase: Literal["off", "briefing", "working", "done", "stopped", "failed"]
    project: str | None
    task: str
    turns: int
    notes: list[LynusNoteSchema]


class LynusPhaseSchema(BaseModel):
    phase: Literal["off", "briefing", "working", "done", "stopped", "failed"]


TaskStatus = Literal["Feita", "Mínima", "Furou", "Planejada"]


class TodayItemSchema(_View):
    time: str | None
    kind: str
    title: str
    detail: str | None
    status: str | None
    id: str | None


class TodaySchema(BaseModel):
    date: dt.date
    items: list[TodayItemSchema]
    unavailable: list[str]


class ParcelSchema(_View):
    id: str
    label: str
    product: str
    store: str
    order: str
    code: str
    url: str
    status: ParcelStatus
    eta: dt.date | None
    updated: dt.datetime
    delivered_at: dt.datetime | None
    note: str
    sources: list[str]

    @field_validator("sources", mode="before")
    @classmethod
    def _sorted(cls, value: frozenset[str]) -> list[str]:
        return sorted(value)


class ParcelSourceSchema(_View):
    name: str
    ok: bool
    checked_at: dt.datetime | None


class AttributionSchema(_View):
    text: str
    url: str


class ParcelsSchema(BaseModel):
    items: list[ParcelSchema]
    sources: list[ParcelSourceSchema]
    attribution: AttributionSchema | None


class ParcelCreateSchema(_Body):
    value: str = Field(min_length=1, max_length=2000)
    label: str = Field(default="", max_length=80)


class ParcelNotificationSchema(_Body):
    store: Literal["amazon", "mercadolivre", "magalu"]
    title: str = Field(max_length=200)
    text: str = Field(max_length=500)
    at: AwareDatetime = Field(strict=True)  # an ISO string, never a number


class TaskStatusSchema(_Body):
    status: TaskStatus


class DayCardSchema(BaseModel):
    front: str
    text: str


class DocumentSchema(BaseModel):
    id: str
    title: str
    status: str
    created: dt.datetime
    reason: str
    has_pdf: bool


class CamerasSchema(BaseModel):
    cameras: list[str]


class LiveViewSchema(BaseModel):
    camera: str
    quality: str


class CameraLiveSchema(BaseModel):
    live: LiveViewSchema | None


class WebRtcOfferSchema(BaseModel):
    sdp: str = Field(min_length=1, max_length=20_000)
    quality: Literal["hd", "sd"] = "hd"


class WebRtcAnswerSchema(BaseModel):
    sdp: str


class CameraMessageSchema(BaseModel):
    message: str


class PtzSchema(BaseModel):
    pan: float = Field(default=0.0, ge=-1.0, le=1.0)
    tilt: float = Field(default=0.0, ge=-1.0, le=1.0)
    zoom: float = Field(default=0.0, ge=-1.0, le=1.0)


class DocumentsSchema(BaseModel):
    documents: list[DocumentSchema]
