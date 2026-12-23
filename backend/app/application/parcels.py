"""Every order the owner is waiting for; Byte speaks when something changes."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from app.domain.briefing import cap
from app.domain.exceptions import (
    ParcelNotFoundError,
    ParcelTooSoonError,
    ReminderNotFoundError,
    ToolArgumentError,
    UnsafeUrlError,
)
from app.domain.parcels import (
    ALL_KINDS,
    KEEP_FOR,
    LIST_FOR,
    MANUAL,
    MAX_PARCELS,
    MAX_PRODUCT,
    STALE_NEWS,
    STATUS_KINDS,
    UNREADABLE_PAGE,
    Parcel,
    ParcelStatus,
    Sighting,
    SourceState,
    clean,
    closest_first,
    combine,
    day_line,
    due_notices,
    matches,
    merge,
    parse_value,
)
from app.domain.reminders import PARCEL_PREFIX, Reminder, ReminderKind
from app.ports.parcels import ParcelLinkPort

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Collection, Sequence
    from datetime import datetime

    from app.domain.parcels import Attribution
    from app.ports.logger import LoggerPort
    from app.ports.parcels import ParcelSourcePort, ParcelStorePort
    from app.ports.reminders import ReminderStorePort

LOOP_SECONDS = 1800.0
SOURCE_TIMEOUT = 30.0
REFRESH_EVERY = timedelta(minutes=1)  # what the owner may ask for
PROBE_SECONDS = 6.0  # under the tool's own timeout
_INVALID = "isso não é um código de rastreio nem um link https"
_UNSAFE = "não abro esse link: ele não leva a uma página pública"
_FULL = f"a lista de encomendas está cheia ({MAX_PARCELS}); apague alguma antes"


class ParcelService:
    def __init__(
        self,
        store: ParcelStorePort,
        sources: Sequence[ParcelSourcePort],
        reminders: ReminderStorePort,
        clock: Callable[[], datetime],
        log: LoggerPort,
        *,
        cancel: Callable[[str], Awaitable[None]] | None = None,
        muted: Callable[[], Awaitable[bool]] | None = None,
        probe_seconds: float = PROBE_SECONDS,
    ) -> None:
        """`cancel` takes back a notice not said yet; `muted` is the owner's "menos disso"."""
        self._store = store
        self._sources = tuple(sources)
        self._reminders = reminders
        self._clock = clock
        self._log = log
        self._cancel_notice = cancel or reminders.remove
        self._muted = muted
        self._links = next((s for s in self._sources if isinstance(s, ParcelLinkPort)), None)
        self._probe_seconds = probe_seconds
        self._states = {s.name: SourceState(s.name) for s in self._sources}
        self._lock = asyncio.Lock()  # every change to the list
        self._refreshing = asyncio.Lock()
        self._asked_at: datetime | None = None

    @property
    def followed(self) -> bool:
        """Whether anything would bring news of a tracking code by itself."""
        return any(s.follows_codes for s in self._sources)

    @property
    def watches_links(self) -> bool:
        return self._links is not None

    @property
    def attribution(self) -> Attribution | None:
        return next((s.attribution for s in self._sources if s.attribution), None)

    def sources(self) -> tuple[SourceState, ...]:
        return tuple(self._states.values())

    async def visible(self) -> tuple[Parcel, ...]:
        now = self._clock()
        return tuple(
            closest_first(
                p
                for p in await self._store.all()
                if p.removed_at is None
                and (p.delivered_at is None or now - p.delivered_at < LIST_FOR)
            )
        )

    async def day_line(self) -> str | None:
        return day_line(await self.visible(), self._clock().date())

    async def track(self, text: str, label: str = "") -> Parcel:
        """A code or an https link the owner gave; the same one twice is the same parcel.

        A link whose page cannot be read is listed all the same, with why in `note` (not stored).
        """
        parsed = parse_value(text)
        if parsed is None:
            raise ToolArgumentError(_INVALID)
        kind, value = parsed
        why_not = await self._probe(value) if kind == "url" else ""
        parcel = await self._add(kind, value, clean(label, MAX_PRODUCT))
        return replace(parcel, note=why_not) if why_not else parcel

    async def _probe(self, url: str) -> str:
        if self._links is None:
            return ""
        try:
            return await asyncio.wait_for(self._links.probe(url), self._probe_seconds)
        except UnsafeUrlError:
            raise ToolArgumentError(_UNSAFE) from None
        except Exception as exc:
            self._log.warning("parcels.probe_failed", error=type(exc).__name__)
            return UNREADABLE_PAGE

    async def _add(self, kind: str, value: str, label: str) -> Parcel:
        async with self._lock:
            typed = Sighting(
                MANUAL,
                ParcelStatus.DESCONHECIDO,
                self._clock(),
                code=value if kind == "code" else "",
                url=value if kind == "url" else "",
            )
            listed = await self._store.all()
            found = matches(listed, typed)
            if live := next((p for p in found if p.removed_at is None), None):
                renamed = replace(live, label=label or live.label, sources=live.sources | {MANUAL})
                if renamed != live:
                    await self._store.put(renamed)
                return renamed
            if sum(p.removed_at is None for p in listed) >= MAX_PARCELS:
                raise ToolArgumentError(_FULL)
            if found:  # forgotten: it comes back with the order number it had
                parcel = replace(
                    found[0],
                    removed_at=None,
                    label=label,
                    updated=typed.at,
                    sources=frozenset({MANUAL}),
                )
            else:
                parcel = replace(merge(None, typed), label=label)
            await self._store.put(parcel)
            self._log.info("parcels.tracked", parcel_id=parcel.id)
            return parcel

    async def forget(self, parcel_id: str) -> None:
        async with self._lock:
            parcel = next(
                (p for p in await self._store.all() if p.id == parcel_id and not p.removed_at),
                None,
            )
            if parcel is None:
                raise ParcelNotFoundError(f"Unknown parcel: {parcel_id!r}")
            await self._cancel(parcel_id, ALL_KINDS)
            if parcel.code or (parcel.store and parcel.order):
                # only what a source would name it by, so that it does not come back
                await self._store.put(
                    Parcel(
                        parcel.id,
                        updated=parcel.updated,
                        code=parcel.code,
                        store=parcel.store,
                        order=parcel.order,
                        removed_at=self._clock(),
                    )
                )
            else:
                await self._store.remove(parcel_id)
            self._log.info("parcels.forgotten", parcel_id=parcel_id)

    async def record(self, sightings: Sequence[Sighting]) -> None:
        if not sightings:
            return
        async with self._lock:
            now = self._clock()
            before = {p.id: p for p in await self._store.all()}
            parcels = dict(before)
            absorbed: dict[str, str] = {}
            hushed: set[str] = set()  # changed by old mail
            loud: set[str] = set()  # moved on by news that is news
            full = 0
            for sighting in sorted(sightings, key=lambda s: s.at):
                # a date in the future would block all later news
                seen = replace(sighting, at=min(sighting.at, now))
                was = dict(parcels)
                full += not self._place(seen, parcels, absorbed)
                _mark(seen, was, parcels, absorbed, hushed=hushed, loud=loud)
            if full:
                self._log.warning("parcels.full", count=full)
            for old, new in absorbed.items():
                stays = new
                while stays in absorbed:  # the one that stayed was itself joined later
                    stays = absorbed[stays]
                await self._move(old, stays, before)
            for parcel in parcels.values():
                if parcel != before.get(parcel.id):
                    old_mail = parcel.id in hushed - loud
                    await self._settle(before.get(parcel.id), parcel, now, old_mail=old_mail)
            for old in absorbed:  # last: what stays is already saved with what they knew
                if old in before:
                    await self._store.remove(old)

    def _place(self, seen: Sighting, parcels: dict[str, Parcel], absorbed: dict[str, str]) -> bool:
        """Joins one sighting to the list being built; False when the list is full."""
        if not (seen.code or seen.url or (seen.store and seen.order)):
            self._log.warning("parcels.unidentified", source=seen.source)
            return True
        found = matches(parcels.values(), seen)
        if any(p.removed_at for p in found):
            return True
        if found:
            order = list(parcels)
            kept, *others = sorted(found, key=lambda p: order.index(p.id))
            for other in others:
                kept = combine(kept, parcels.pop(other.id))
                absorbed[other.id] = kept.id
            parcels[kept.id] = merge(kept, seen)
            return True
        if seen.url and not (seen.code or (seen.store and seen.order)):
            return True  # a page only changes its own parcel: deleted meanwhile, it stays gone
        if sum(p.removed_at is None for p in parcels.values()) >= MAX_PARCELS:
            return False
        parcel = merge(None, seen)
        parcels[parcel.id] = parcel
        return True

    async def refresh(self) -> None:
        async with self._refreshing:
            now = self._clock()
            listed = tuple(p for p in await self._store.all() if p.removed_at is None)
            found = await asyncio.gather(*(self._ask(s, listed, now) for s in self._sources))
            await self.record([seen for batch in found for seen in batch])
            async with self._lock:
                await self._sweep(self._clock())

    async def refresh_now(self) -> None:
        now = self._clock()
        if self._asked_at is not None and now - self._asked_at < REFRESH_EVERY:
            raise ParcelTooSoonError("acabei de atualizar; espere um minuto")
        self._asked_at = now
        await self.refresh()

    async def _ask(
        self, source: ParcelSourcePort, listed: tuple[Parcel, ...], now: datetime
    ) -> Sequence[Sighting]:
        try:
            found = await asyncio.wait_for(source.fetch(listed, now), SOURCE_TIMEOUT)
        except Exception as exc:
            self._states[source.name] = replace(self._states[source.name], ok=False)
            self._log.warning("parcels.source_failed", source=source.name, error=type(exc).__name__)
            return ()
        self._states[source.name] = SourceState(source.name, True, now)
        return found

    async def _sweep(self, now: datetime) -> None:
        """Late and quiet come with time alone; what is old leaves the file."""
        for parcel in await self._store.all():
            gone = parcel.removed_at or parcel.delivered_at
            if gone is not None and now - gone >= KEEP_FOR:
                await self._store.remove(parcel.id)
            elif parcel.removed_at is None:
                said = await self._announce(parcel, now, _stale_kinds(parcel, now))
                if said != parcel:
                    await self._store.put(said)

    async def _settle(
        self, before: Parcel | None, parcel: Parcel, now: datetime, *, old_mail: bool
    ) -> None:
        dropped = before.announced - parcel.announced if before else frozenset[str]()
        delivered = parcel.status is ParcelStatus.ENTREGUE
        if delivered and (before is None or before.status is not ParcelStatus.ENTREGUE):
            dropped |= ALL_KINDS - {"delivered"}
        await self._cancel(parcel.id, dropped)
        first_and_over = before is None and (delivered or now - parcel.updated > STALE_NEWS)
        silent = ALL_KINDS if first_and_over else _stale_kinds(parcel, now)
        if old_mail:  # "out" stays: one that left today is still to come
            silent |= ALL_KINDS - {"out"}
        said = await self._announce(parcel, now, silent)
        await self._store.put(said)
        self._log.info(
            "parcels.changed",
            parcel_id=said.id,
            source=",".join(sorted(said.sources)),
            status=said.status.value,
        )

    async def _announce(self, parcel: Parcel, now: datetime, silent: Collection[str]) -> Parcel:
        due = due_notices(parcel, now)
        if not due:
            return parcel
        muted = await self._is_muted()
        for notice in due:
            if not (muted or notice.kind in silent or notice.expires_at <= now):
                rid = f"{PARCEL_PREFIX}{parcel.id}-{notice.kind}"
                try:
                    await self._reminders.put(
                        Reminder(
                            rid, cap(notice.text), now, ReminderKind.REMINDER, notice.expires_at
                        )
                    )
                except Exception as exc:  # not marked: the next sweep tries again
                    self._log.warning("parcels.notice_failed", error=type(exc).__name__)
                    continue
            parcel = replace(parcel, announced=parcel.announced | {notice.kind})
        return parcel

    async def _move(self, old: str, new: str, before: dict[str, Parcel]) -> None:
        """Notices not said yet follow the parcel to the id that stays."""
        said = before[new].announced if new in before else frozenset[str]()
        prefix = f"{PARCEL_PREFIX}{old}-"
        for reminder in await self._reminders.all():
            kind = reminder.id.removeprefix(prefix)
            if reminder.id.startswith(prefix) and kind not in said:
                await self._reminders.put(replace(reminder, id=f"{PARCEL_PREFIX}{new}-{kind}"))
        await self._cancel(old, ALL_KINDS)

    async def _cancel(self, parcel_id: str, kinds: Collection[str]) -> None:
        for kind in sorted(kinds):
            with contextlib.suppress(ReminderNotFoundError):
                await self._cancel_notice(f"{PARCEL_PREFIX}{parcel_id}-{kind}")

    async def _is_muted(self) -> bool:
        if self._muted is None:
            return False
        try:
            return await self._muted()
        except Exception as exc:  # the gate only adds restraint
            self._log.warning("parcels.mute_unknown", error=type(exc).__name__)
            return False


def _mark(
    seen: Sighting,
    was: dict[str, Parcel],
    parcels: dict[str, Parcel],
    absorbed: dict[str, str],
    *,
    hushed: set[str],
    loud: set[str],
) -> None:
    """Which parcels this sighting changed as old mail, and which it moved on as news."""
    for pid, parcel in parcels.items():
        old = was.get(pid)
        if parcel == old:
            continue
        if seen.silent:
            hushed.add(pid)
        elif parcel.status is not (old.status if old else ParcelStatus.DESCONHECIDO):
            loud.add(pid)
    for gone in was.keys() - parcels.keys():
        for marked in (hushed, loud):
            if gone in marked:
                marked.add(absorbed[gone])


def _stale_kinds(parcel: Parcel, now: datetime) -> frozenset[str]:
    """Old news is not told; a promise that ran out and a silence are told when they happen."""
    return STATUS_KINDS if now - parcel.updated > STALE_NEWS else frozenset()


async def run_parcels(
    service: ParcelService,
    log: LoggerPort,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Lifespan loop."""
    while True:
        try:
            await service.refresh()
        except Exception as exc:
            log.error("parcels.loop_failed", error=type(exc).__name__)
        await sleep(LOOP_SECONDS)
