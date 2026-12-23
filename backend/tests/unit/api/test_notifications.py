from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.silent_speech import SilentSpeech
from app.api.deps import (
    get_notify_slot,
    get_owner_filter,
    get_reminder_hub,
    get_server_speaker,
    get_settings,
    get_status_hub,
    get_wall_clock,
)
from app.api.live_slot import LiveSlot
from app.api.notifications import (
    SYNC_EVERY_TICKS,
    WebSocketListener,
    reported_owner_only,
    reported_volume,
    router,
    run_reminders,
)
from app.application.owner_filter import OwnerFilter, OwnerOutcome
from app.application.reminder_hub import ReminderHub
from app.application.server_speaker import ServerSpeaker
from app.application.status import StatusHub
from app.domain.reminders import Reminder, ReminderKind
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from pathlib import Path

URL = "/api/v1/ws/notifications"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
IDLE = {
    "type": "status",
    "mood": "normal",
    "focus_until": None,
    "attention": None,
    "now": NOW.isoformat(),
}


async def _no_focus() -> datetime | None:
    return None


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.store = JsonReminderStore(tmp_path / "r.json")
        self.log = RecordingLogger()
        self.hub = ReminderHub(self.store, SilentSpeech(), InMemoryCalendar(), self.log)
        self.speaker = ServerSpeaker()
        self.owner = OwnerFilter()
        self.status = StatusHub(_no_focus, lambda: NOW, self.log)
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_settings] = make_settings
        app.dependency_overrides[get_reminder_hub] = lambda: self.hub
        app.dependency_overrides[get_notify_slot] = LiveSlot
        app.dependency_overrides[get_wall_clock] = lambda: lambda: NOW
        app.dependency_overrides[get_server_speaker] = lambda: self.speaker
        app.dependency_overrides[get_owner_filter] = lambda: self.owner
        app.dependency_overrides[get_status_hub] = lambda: self.status
        self.client = TestClient(app)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def put(env: Env, rid: str = "r1", kind: ReminderKind = ReminderKind.ALARM) -> None:
    asyncio.run(env.store.put(Reminder(rid, "acordar", NOW - timedelta(minutes=1), kind)))


@pytest.mark.unit
def test_missing_token_closes_the_socket(env: Env) -> None:
    with pytest.raises(WebSocketDisconnect), env.client.websocket_connect(URL) as ws:
        ws.receive_json()


@pytest.mark.unit
def test_backlog_is_pushed_on_connect_and_ack_removes_it(env: Env) -> None:
    put(env)
    with env.client.websocket_connect(URL, headers=AUTH) as ws:
        assert ws.receive_json() == {"type": "reminder", "id": "r1", "kind": "alarme"}
        assert ws.receive_bytes() == b""
        ws.send_text("not json")
        ws.send_text(json.dumps({"type": "ack", "id": "../../etc"}))
        ws.send_text(json.dumps({"type": "ack", "id": "r1"}))
        ws.send_text(json.dumps({"type": "ping"}))
        assert ws.receive_json() == IDLE
    assert asyncio.run(env.store.all()) == ()


@pytest.mark.unit
def test_unacked_reminder_comes_back_on_reconnect(env: Env) -> None:
    put(env)
    for _ in range(2):
        with env.client.websocket_connect(URL, headers=AUTH) as ws:
            assert ws.receive_json()["id"] == "r1"
            ws.receive_bytes()


@pytest.mark.unit
def test_the_speaker_volume_goes_to_the_linked_client_and_unlinks_on_close(env: Env) -> None:
    with env.client.websocket_connect(URL, headers=AUTH) as ws:
        assert ws.receive_json() == IDLE
        assert ws.portal.call(env.speaker.set, 30)
        assert ws.receive_json() == {"type": "volume", "level": 30}
        assert env.speaker.linked
    assert not env.speaker.linked


@pytest.mark.unit
def test_only_an_integer_volume_report_counts() -> None:
    assert reported_volume(json.dumps({"type": "volume", "level": 42})) == 42
    assert reported_volume(json.dumps({"type": "volume", "level": True})) is None
    assert reported_volume(json.dumps({"type": "volume", "level": "42"})) is None
    assert reported_volume(json.dumps({"type": "ack", "level": 42})) is None
    assert reported_volume("[1]") is None


@pytest.mark.unit
def test_the_owner_filter_goes_to_the_linked_client_and_its_report_answers(env: Env) -> None:
    with env.client.websocket_connect(URL, headers=AUTH) as ws:
        assert ws.receive_json() == IDLE
        asked = ws.portal.start_task_soon(env.owner.set, True)
        assert ws.receive_json() == {"type": "owner_only", "on": True}
        ws.send_json({"type": "owner_only", "on": True, "ready": True})
        assert asked.result(timeout=5) is OwnerOutcome.DONE
    assert not env.owner.linked


@pytest.mark.unit
def test_only_two_booleans_make_an_owner_report() -> None:
    report = {"type": "owner_only", "on": False, "ready": True}
    assert reported_owner_only(json.dumps(report)) == (False, True)
    assert reported_owner_only(json.dumps(report | {"on": "false"})) is None
    assert reported_owner_only(json.dumps(report | {"ready": 1})) is None
    assert reported_owner_only(json.dumps(report | {"type": "volume"})) is None
    assert reported_owner_only("[1]") is None


class StopLoopError(Exception):
    pass


class FlakyHub(ReminderHub):
    def __init__(self, tmp_path: Path) -> None:
        super().__init__(
            JsonReminderStore(tmp_path / "r.json"),
            SilentSpeech(),
            InMemoryCalendar(),
            RecordingLogger(),
        )
        self.calls: list[str] = []

    async def tick(self, now: datetime) -> None:
        self.calls.append("tick")
        raise RuntimeError("bad data")

    async def sync_calendar(self, now: datetime) -> None:
        self.calls.append("sync")


@pytest.mark.unit
async def test_loop_ticks_every_round_syncs_every_five_minutes_and_survives_errors(
    tmp_path: Path,
) -> None:
    hub, log = FlakyHub(tmp_path), RecordingLogger()
    rounds = 0

    async def sleep(seconds: float) -> None:
        nonlocal rounds
        rounds += 1
        if rounds > SYNC_EVERY_TICKS:
            raise StopLoopError

    with pytest.raises(StopLoopError):
        await run_reminders(hub, lambda: NOW, log, sleep=sleep)
    assert hub.calls.count("sync") == 2
    assert hub.calls.count("tick") == SYNC_EVERY_TICKS + 1
    assert log.names().count("reminders.failed") == SYNC_EVERY_TICKS + 1


@pytest.mark.unit
def test_a_question_says_so_and_an_old_client_just_acks_it(env: Env) -> None:
    question = Reminder("auto-study-1", "Terminou?", NOW, ReminderKind.REMINDER, ask=True)
    asyncio.run(env.store.put(question))
    with env.client.websocket_connect(URL, headers=AUTH) as ws:
        assert ws.receive_json() == {
            "type": "reminder",
            "id": "auto-study-1",
            "kind": "lembrete",
            "ask": True,
        }
        ws.receive_bytes()
        ws.send_text(json.dumps({"type": "ack", "id": "auto-study-1"}))
    assert asyncio.run(env.store.all()) == ()


class SlowSocket:
    """Stops between a reminder's header and its audio until told to go on."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.go = asyncio.Event()

    async def send_json(self, data: dict[str, object]) -> None:
        self.sent.append(str(data["type"]))

    async def send_bytes(self, data: bytes) -> None:
        await self.go.wait()
        self.sent.append("audio")


@pytest.mark.unit
async def test_nothing_lands_between_a_reminders_header_and_its_audio() -> None:
    socket = SlowSocket()
    listener = WebSocketListener(socket, lambda: NOW)  # pyright: ignore[reportArgumentType]
    reminder = Reminder("r1", "x", NOW, ReminderKind.REMINDER)
    pair = asyncio.create_task(listener.push(reminder, b""))
    await asyncio.sleep(0)
    others = [
        asyncio.create_task(listener.status({"mood": "normal"})),
        asyncio.create_task(listener.send({"type": "volume", "level": 1})),
    ]
    await asyncio.sleep(0)
    socket.go.set()
    await asyncio.gather(pair, *others)
    assert socket.sent == ["reminder", "audio", "status", "volume"]


class JsonSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send_json(self, data: dict[str, object]) -> None:
        self.sent.append(data)


@pytest.mark.unit
async def test_the_time_is_stamped_when_sent_and_does_not_count_as_a_change() -> None:
    times = [NOW, NOW + timedelta(minutes=1)]
    socket = JsonSocket()
    listener = WebSocketListener(socket, lambda: times.pop(0))  # pyright: ignore[reportArgumentType]
    hub = StatusHub(_no_focus, lambda: NOW, RecordingLogger())

    await hub.send(listener)
    await hub.tick()

    assert [message["now"] for message in socket.sent] == [NOW.isoformat()]
