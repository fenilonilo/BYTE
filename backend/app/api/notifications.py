from __future__ import annotations

import asyncio
import contextlib
import json
import re
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.auth import accept_authorized
from app.api.deps import (
    get_notify_slot,
    get_owner_filter,
    get_reminder_hub,
    get_server_speaker,
    get_settings,
    get_status_hub,
    get_wall_clock,
)
from app.application.reminder_hub import ReminderListener
from app.application.status import StatusListener

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping
    from datetime import datetime

    from app.api.live_slot import LiveSlot
    from app.application.owner_filter import OwnerFilter
    from app.application.reminder_hub import ReminderHub
    from app.application.server_speaker import ServerSpeaker
    from app.application.status import StatusHub
    from app.config import Settings
    from app.domain.reminders import Reminder
    from app.ports.logger import LoggerPort

TICK_SECONDS = 5.0
SYNC_EVERY_TICKS = 60  # five minutes
REMINDER_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

router = APIRouter()


class WebSocketListener(ReminderListener, StatusListener):
    """Everything sent on one device link goes through here, under one lock."""

    def __init__(self, websocket: WebSocket, clock: Callable[[], datetime]) -> None:
        self._ws = websocket
        self._clock = clock
        # a client drops a reminder whose audio does not come right after its header
        self._sending = asyncio.Lock()

    async def send(self, message: Mapping[str, object]) -> None:
        async with self._sending:
            await self._ws.send_json(message)

    async def status(self, payload: Mapping[str, str | None]) -> None:
        # the board has no clock of its own; stamped after the wait, so it is never stale
        async with self._sending:
            now = self._clock().isoformat()
            await self._ws.send_json({"type": "status", **payload, "now": now})

    async def push(self, reminder: Reminder, audio: bytes) -> None:
        # a dead link never acks, so the reminder goes out again on the next connection
        with contextlib.suppress(Exception):
            header: dict[str, object] = {
                "type": "reminder",
                "id": reminder.id,
                "kind": reminder.kind,
            }
            if reminder.ask:
                header["ask"] = True
            async with self._sending:
                await self._ws.send_json(header)
                await self._ws.send_bytes(audio)


def _field(text: str, kind: str, key: str) -> object:
    """`key` of a JSON message whose type is `kind`; None for anything else."""
    try:
        message = json.loads(text)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("type") != kind:  # pyright: ignore[reportUnknownMemberType]
        return None
    return message.get(key)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def _acked_id(text: str) -> str | None:
    rid = _field(text, "ack", "id")
    return rid if isinstance(rid, str) and REMINDER_ID.match(rid) else None


def reported_volume(text: str) -> int | None:
    level = _field(text, "volume", "level")
    return level if isinstance(level, int) and not isinstance(level, bool) else None


def reported_owner_only(text: str) -> tuple[bool, bool] | None:
    """(on, ready) from the voice client's report; None for anything else."""
    on, ready = _field(text, "owner_only", "on"), _field(text, "owner_only", "ready")
    return (on, ready) if isinstance(on, bool) and isinstance(ready, bool) else None


@router.websocket("/ws/notifications")
async def notifications(
    websocket: WebSocket,
    *,
    settings: Settings = Depends(get_settings),
    hub: ReminderHub = Depends(get_reminder_hub),
    slot: LiveSlot = Depends(get_notify_slot),
    clock: Callable[[], datetime] = Depends(get_wall_clock),
    speaker: ServerSpeaker = Depends(get_server_speaker),
    owner: OwnerFilter = Depends(get_owner_filter),
    status: StatusHub = Depends(get_status_hub),
) -> None:
    if not await accept_authorized(websocket, settings.api_token):
        return
    await slot.claim(websocket)
    listener = WebSocketListener(websocket, clock)
    hub.attach(listener)

    async def set_volume(level: int) -> None:
        # a dead link drops it; the next client reports what the card holds
        with contextlib.suppress(Exception):
            await listener.send({"type": "volume", "level": level})

    async def set_owner(on: bool) -> None:
        with contextlib.suppress(Exception):  # no report follows: the state stays unknown
            await listener.send({"type": "owner_only", "on": on})

    speaker.attach(set_volume)
    owner.attach(set_owner)
    try:
        await hub.tick(clock())  # the backlog goes out on connect, not 5 s later
        await status.send(listener)  # after the backlog: it never delays a due alarm
        async for text in websocket.iter_text():
            rid = _acked_id(text)
            if rid is not None:
                await hub.ack(rid)
            level = reported_volume(text)
            if level is not None:
                speaker.reported(level)
            report = reported_owner_only(text)
            if report is not None:
                owner.reported(*report)
    except WebSocketDisconnect:
        pass
    finally:
        speaker.detach(set_volume)
        owner.detach(set_owner)
        hub.detach(listener)
        status.detach(listener)
        slot.release(websocket)


async def _guarded(log: LoggerPort, step: str, work: Awaitable[None]) -> None:
    try:
        await work
    except Exception as exc:  # the loop must outlive Google outages and bad data
        log.error("reminders.failed", step=step, error=type(exc).__name__)


async def run_reminders(
    hub: ReminderHub,
    clock: Callable[[], datetime],
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Background loop of the lifespan: fire due reminders, refresh calendar warnings."""
    # ponytail: polling every 5 s; sleep until the next due time if that ever matters
    ticks = 0
    while True:
        if ticks % SYNC_EVERY_TICKS == 0:
            await _guarded(log, "sync", hub.sync_calendar(clock()))
        await _guarded(log, "tick", hub.tick(clock()))
        ticks += 1
        await sleep(TICK_SECONDS)
