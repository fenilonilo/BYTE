from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast

from app.domain.notices import (
    Missed,
    NoticeClass,
    NoticeContext,
    day_end,
    day_key,
    kind_of,
    notice_class,
    quiet_now,
)
from app.domain.reminders import PARCEL_PREFIX

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Collection
    from datetime import time

    from app.domain.reminders import Reminder
    from app.ports.state import StatePort

_STATE = "notices"
_MISSED = "missed"
_FIRED = "fired"  # {"ids": {reminder id: when}}
FIRED_KEPT = timedelta(days=7)
MISSED_KEPT = 20
HELD_KEPT = 100


def _strings(value: object) -> list[str]:
    return cast("list[str]", value) if isinstance(value, list) else []


def _quiet_until(data: dict[str, object]) -> datetime | None:
    value = data.get("quiet_until")
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def _decode(data: dict[str, object]) -> tuple[Missed, ...]:
    return tuple(
        Missed(i["text"], datetime.fromisoformat(i["at"]), i.get("kind", ""))
        for i in cast("list[dict[str, str]]", data.get("items", []))
    )


class NoticeDesk:
    """What the gate remembers: the quiet day, what was held, counted, muted and missed."""

    def __init__(
        self,
        state: StatePort,
        clock: Callable[[], datetime],
        window: tuple[time, time] | None,
        *,
        talking: Callable[[], bool],
        away: Callable[[], Awaitable[bool]],
        focused: Callable[[], Awaitable[bool]] | None = None,
    ) -> None:
        self._state = state
        self._clock = clock
        self._window = window
        self._talking = talking
        self._away = away
        self._focused = focused
        self._lock = asyncio.Lock()

    async def context(self) -> NoticeContext:
        now = self._clock()
        data = await self._state.read(_STATE)
        until = _quiet_until(data)
        today = data.get("day") == day_key(now).isoformat()
        return NoticeContext(
            quiet=quiet_now(self._window, now) or (until is not None and now < until),
            talking=self._talking(),
            away=await self._away(),
            spontaneous_today=len(_strings(data.get("counted"))) if today else 0,
            focused=self._focused is not None and await self._focused(),
        )

    def quiet_hours_end(self) -> datetime | None:
        """When the configured quiet hours in effect now end; None outside them."""
        now = self._clock()
        if self._window is None or not quiet_now(self._window, now):
            return None
        end = datetime.combine(now.date(), self._window[1], now.tzinfo)
        return end if end > now else end + timedelta(days=1)

    async def quiet_today(self, on: bool) -> bool:
        """Turning it off returns True when there is something the owner can ask to hear."""
        now = self._clock()
        data = await self._state.read(_STATE)
        until = _quiet_until(data)
        if on:
            await self._change(lambda d: d.update(quiet_until=day_end(now).isoformat()))
            return False
        # nothing to end: moving the mark would drop what a conversation is holding
        if until is None or now >= until:
            return False
        await self._change(lambda d: d.update(quiet_until=now.isoformat()))
        return bool(data.get("held") or (await self._state.read(_MISSED)).get("items"))

    async def silenced(self, reminder: Reminder) -> bool:
        """It waited through a quiet day that is over: it is missed, not spoken."""
        until = _quiet_until(await self._state.read(_STATE))
        return until is not None and until <= self._clock() and reminder.at < until

    async def held(self) -> frozenset[str]:
        return frozenset(_strings((await self._state.read(_STATE)).get("held")))

    async def hold(self, reminder_id: str) -> bool:
        """True the first time."""
        if reminder_id in await self.held():
            return False
        await self._change(
            lambda d: d.update(held=[*_strings(d.get("held")), reminder_id][-HELD_KEPT:])
        )
        return True

    async def unhold(self, reminder_id: str) -> None:
        await self._change(
            lambda d: d.update(held=[i for i in _strings(d.get("held")) if i != reminder_id])
        )

    async def delivered(self, reminder: Reminder) -> None:
        if reminder.id.startswith(PARCEL_PREFIX):  # "menos disso" reaches it; not counted
            await self._change(lambda d: d.update(last_kind=kind_of(reminder.id)))
            return
        if notice_class(reminder) is not NoticeClass.SPONTANEOUS:
            return
        day = day_key(self._clock()).isoformat()

        def count(data: dict[str, object]) -> None:
            ids = _strings(data.get("counted")) if data.get("day") == day else []
            data.update(
                day=day,
                counted=ids if reminder.id in ids else [*ids, reminder.id],
                last_kind=kind_of(reminder.id),
            )

        await self._change(count)

    async def last_kind(self) -> str | None:
        kind = (await self._state.read(_STATE)).get("last_kind")
        return kind if isinstance(kind, str) else None

    async def mute(self, kind: str, days: int) -> None:
        until = (self._clock() + timedelta(days=days)).isoformat()
        await self._change(
            lambda d: d.update(muted={**cast("dict[str, str]", d.get("muted", {})), kind: until})
        )

    async def is_muted(self, kind: str) -> bool:
        muted = cast("dict[str, str]", (await self._state.read(_STATE)).get("muted", {}))
        return kind in muted and self._clock() < datetime.fromisoformat(muted[kind])

    async def fired(self, reminder_id: str) -> bool:
        """Whether a notice Byte made by itself was already raised."""
        return reminder_id in cast(
            "dict[str, str]", (await self._state.read(_FIRED)).get("ids", {})
        )

    async def remember_fired(self, reminder_id: str) -> None:
        now = self._clock()

        def add(data: dict[str, object]) -> None:
            ids = cast("dict[str, str]", data.get("ids", {}))
            data["ids"] = {
                i: at for i, at in ids.items() if now - datetime.fromisoformat(at) < FIRED_KEPT
            } | {reminder_id: now.isoformat()}

        await self._change(add, _FIRED)

    async def missed(self, reminder: Reminder) -> None:
        if reminder.ask:  # read back later it would invite a "sim" that no longer counts
            return
        kind = kind_of(reminder.id)
        entry = {"text": reminder.text, "at": reminder.at.isoformat(), "kind": kind}

        def add(data: dict[str, object]) -> None:
            items = cast("list[dict[str, str]]", data.get("items", []))
            data["items"] = [*items, entry][-MISSED_KEPT:]

        await self._change(add, _MISSED)

    async def missed_items(self) -> tuple[Missed, ...]:
        return _decode(await self._state.read(_MISSED))

    async def take_missed(self, only: Collection[Missed] | None = None) -> tuple[Missed, ...]:
        """Removes `only` those (all when None); what arrived meanwhile stays."""
        taken: list[Missed] = []

        def take(data: dict[str, object]) -> None:
            items = cast("list[dict[str, str]]", data.get("items", []))
            found = _decode(data)
            keep = [only is not None and m not in only for m in found]
            taken.extend(m for m, kept in zip(found, keep, strict=True) if not kept)
            if taken:
                data["items"] = [i for i, kept in zip(items, keep, strict=True) if kept]

        await self._change(take, _MISSED)
        return tuple(taken)

    async def _change(self, change: Callable[[dict[str, object]], None], key: str = _STATE) -> None:
        async with self._lock:  # the hub's tick and the tools interleave at every await
            data = await self._state.read(key)
            before = copy.deepcopy(data)
            change(data)
            if data != before:
                await self._state.write(key, data)
