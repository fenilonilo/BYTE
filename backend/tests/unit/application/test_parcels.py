from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_parcels import InMemoryParcelStore
from app.adapters.memory.in_memory_state import InMemoryState
from app.adapters.memory.silent_speech import SilentSpeech
from app.application.notice_desk import NoticeDesk
from app.application.parcels import ParcelService, run_parcels
from app.application.reminder_hub import ReminderHub
from app.application.tools.notices import Quiet
from app.domain.exceptions import (
    ParcelNotFoundError,
    ParcelSourceError,
    ParcelTooSoonError,
    ToolArgumentError,
    UnsafeUrlError,
)
from app.domain.notices import NoticeClass, notice_class
from app.domain.parcels import (
    MANUAL,
    UNREADABLE_PAGE,
    Parcel,
    ParcelStatus as S,
    Sighting,
)
from app.domain.reminders import PARCEL_KIND
from app.ports.parcels import ParcelLinkPort, ParcelSourcePort
from tests.fakes.logger import RecordingLogger
from tests.fakes.push import RecordingPush

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from pathlib import Path

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
CODE = "AB123456789BR"
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


class Source(ParcelSourcePort):
    def __init__(self, name: str = "tracker") -> None:
        self.name = name
        self.found: list[Sighting] = []
        self.error: Exception | None = None
        self.hang = False
        self.asked: list[tuple[Parcel, ...]] = []

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        self.asked.append(tuple(parcels))
        if self.hang:
            await asyncio.sleep(60)
        if self.error:
            raise self.error
        return self.found


class Counting(InMemoryParcelStore):
    writes = 0

    async def put(self, parcel: Parcel) -> None:
        self.writes += 1
        await super().put(parcel)


class Kit:
    def __init__(self, tmp_path: Path, *sources: ParcelSourcePort, **kwargs: object) -> None:
        self.now = NOW
        self.store = Counting()
        self.reminders = JsonReminderStore(tmp_path / "reminders.json")
        self.log = RecordingLogger()
        self.service = ParcelService(
            self.store,
            sources,
            self.reminders,
            lambda: self.now,
            self.log,
            **kwargs,  # type: ignore[arg-type]
        )

    async def see(
        self, status: S = S.DESCONHECIDO, at: datetime | None = None, **f: object
    ) -> None:
        f.setdefault("source", "gmail")
        f.setdefault("code", CODE)
        await self.service.record(
            [Sighting(status=status, at=at or self.now, **f)]  # type: ignore[arg-type]
        )

    async def only(self) -> Parcel:
        (p,) = await self.store.all()
        return p

    async def kinds(self) -> list[str]:
        return sorted(r.id.rsplit("-", 1)[1] for r in await self.reminders.all())


@pytest.fixture
def kit(tmp_path: Path) -> Kit:
    return Kit(tmp_path)


async def test_track_returns_the_same_parcel_for_the_same_code(kit: Kit) -> None:
    first = await kit.service.track(CODE, "Fone\n" + "x" * 100)
    again = await kit.service.track("ab 123 456 789 br")
    assert again.id == first.id
    assert len(first.label) == 80
    assert again.label == first.label
    assert (first.status, first.sources) == (S.DESCONHECIDO, {MANUAL})
    assert len(await kit.store.all()) == 1
    assert (await kit.service.track(CODE, "presente")).label == "presente"


async def test_track_refuses_anything_else(kit: Kit) -> None:
    with pytest.raises(ToolArgumentError, match="código"):
        await kit.service.track("minha encomenda " + CODE)
    assert await kit.store.all() == ()


async def test_a_link_twice_is_one_parcel(kit: Kit) -> None:
    a = await kit.service.track("https://loja.test/r/1")
    assert (await kit.service.track("https://loja.test/r/1")).id == a.id


async def test_label_wins_over_the_product_a_source_brings(kit: Kit) -> None:
    await kit.service.track(CODE, "presente")
    await kit.see(S.SAIU_PARA_ENTREGA, product="Caixa 12x")
    (notice,) = await kit.reminders.all()
    assert notice.text == "Sua encomenda, presente, saiu para entrega."


async def test_one_notice_per_event_from_two_sources(kit: Kit) -> None:
    async with asyncio.timeout(5):
        await asyncio.gather(
            kit.see(S.SAIU_PARA_ENTREGA, source="gmail"),
            kit.see(S.SAIU_PARA_ENTREGA, source="phone", at=NOW - timedelta(seconds=30)),
        )
    (notice,) = await kit.reminders.all()
    p = await kit.only()
    assert notice.id == f"parcel-{p.id}-out"
    assert (notice.at, notice.expires_at) == (NOW, datetime(2026, 12, 24, tzinfo=UTC))
    assert p.sources == {"gmail", "phone"}
    assert p.announced == {"out"}
    await kit.reminders.remove(notice.id)  # heard
    await kit.see(S.SAIU_PARA_ENTREGA, at=NOW + HOUR, source="phone")
    assert await kit.reminders.all() == ()


async def test_an_unchanged_sighting_writes_nothing(kit: Kit) -> None:
    await kit.see(S.ENVIADO)
    before = kit.store.writes
    await kit.see(S.ENVIADO)
    await kit.see(S.PEDIDO, at=NOW - HOUR)
    assert kit.store.writes == before


@pytest.mark.parametrize(
    ("status", "age"), [(S.ENTREGUE, timedelta(0)), (S.SAIU_PARA_ENTREGA, 25 * HOUR)]
)
async def test_first_seen_delivered_or_old_is_silent(kit: Kit, status: S, age: timedelta) -> None:
    await kit.see(status, at=NOW - age, eta=date(2026, 12, 1))
    assert await kit.reminders.all() == ()
    assert (await kit.only()).announced


async def test_old_news_of_a_known_parcel_is_silent_but_late_is_not(kit: Kit) -> None:
    await kit.see(S.ENVIADO, at=NOW - 3 * DAY)
    await kit.see(S.SAIU_PARA_ENTREGA, at=NOW - 2 * DAY, eta=date(2026, 12, 21))
    assert await kit.kinds() == ["late"]
    assert "out" in (await kit.only()).announced


async def test_delivered_cancels_what_was_not_said(kit: Kit) -> None:
    await kit.see(S.SAIU_PARA_ENTREGA)
    await kit.see(S.ENTREGUE, at=NOW + HOUR)
    assert await kit.kinds() == ["delivered"]


async def test_a_failed_attempt_then_out_again_is_said_again(kit: Kit) -> None:
    await kit.see(S.SAIU_PARA_ENTREGA)
    await kit.see(S.PROBLEMA, at=NOW + HOUR)
    assert await kit.kinds() == ["problem"]  # the unsaid "out" is no longer true
    await kit.see(S.SAIU_PARA_ENTREGA, at=NOW + 2 * HOUR)
    assert await kit.kinds() == ["out"]


async def test_muted_is_marked_without_a_word(tmp_path: Path) -> None:
    async def muted() -> bool:
        return True

    kit = Kit(tmp_path, muted=muted)
    await kit.see(S.SAIU_PARA_ENTREGA)
    assert await kit.reminders.all() == ()
    assert (await kit.only()).announced == {"out"}


async def test_parcels_of_a_code_and_of_an_order_become_one(kit: Kit) -> None:
    await kit.see(S.SAIU_PARA_ENTREGA, code="", store="amazon", order="701-1")
    older = await kit.only()
    await kit.see(S.ENVIADO, at=NOW - HOUR, product="Fone")
    assert len(await kit.store.all()) == 2
    newer = (await kit.store.all())[1]
    await kit.see(S.PROBLEMA, at=NOW - 2 * HOUR, store="amazon", order="701-1")
    p = await kit.only()
    assert (p.id, p.code, p.product) == (older.id, CODE, "Fone")
    assert p.status is S.SAIU_PARA_ENTREGA
    assert p.id != newer.id
    assert await kit.kinds() == ["out"]


async def test_a_pending_notice_follows_the_merge(kit: Kit) -> None:
    await kit.see(S.ENVIADO, code="", store="amazon", order="701-1")
    older = await kit.only()
    await kit.see(S.SAIU_PARA_ENTREGA)
    await kit.see(S.SAIU_PARA_ENTREGA, store="amazon", order="701-1")
    (notice,) = await kit.reminders.all()
    assert notice.id == f"parcel-{older.id}-out"


async def test_nothing_to_join_on_is_ignored(kit: Kit) -> None:
    await kit.see(S.SAIU_PARA_ENTREGA, code="", store="amazon")
    assert await kit.store.all() == ()
    assert "parcels.unidentified" in kit.log.names()


async def test_news_from_the_future_does_not_block_later_news(kit: Kit) -> None:
    await kit.see(S.ENVIADO, at=NOW + 30 * DAY)
    kit.now = NOW + HOUR
    await kit.see(S.ENTREGUE)
    assert (await kit.only()).status is S.ENTREGUE


async def test_at_most_200(kit: Kit) -> None:
    await kit.service.record(
        [Sighting("gmail", S.ENVIADO, NOW, code=f"AB{i:09d}BR") for i in range(201)]
    )
    assert len(await kit.store.all()) == 200
    assert kit.log.names().count("parcels.full") == 1
    with pytest.raises(ToolArgumentError, match="cheia"):
        await kit.service.track("ZZ999999999BR")


async def test_forgotten_stays_forgotten_until_typed_again_or_60_days(kit: Kit) -> None:
    await kit.see(S.SAIU_PARA_ENTREGA, store="amazon", order="701-1", product="Fone")
    p = await kit.only()
    await kit.service.forget(p.id)
    assert await kit.service.visible() == ()
    assert await kit.reminders.all() == ()
    assert (await kit.only()).product == ""
    await kit.see(S.ENTREGUE, at=NOW + HOUR)
    await kit.see(S.ENTREGUE, at=NOW + HOUR, code="", store="amazon", order="701-1")
    assert await kit.service.visible() == ()
    assert await kit.reminders.all() == ()
    with pytest.raises(ParcelNotFoundError):
        await kit.service.forget(p.id)
    again = await kit.service.track(CODE)
    assert [v.id for v in await kit.service.visible()] == [again.id]
    await kit.service.forget(again.id)
    kit.now = NOW + 60 * DAY
    await kit.service.refresh()
    assert await kit.store.all() == ()


async def test_retyping_a_forgotten_code_keeps_its_order(kit: Kit) -> None:
    await kit.see(S.ENVIADO, store="amazon", order="701-1")
    p = await kit.only()
    await kit.service.forget(p.id)
    assert (await kit.service.track(CODE, "fone")).id == p.id
    await kit.see(S.SAIU_PARA_ENTREGA, code="", store="amazon", order="701-1")
    again = await kit.only()
    assert (again.status, again.label) == (S.SAIU_PARA_ENTREGA, "fone")


async def test_a_full_list_does_not_forget_what_was_deleted(kit: Kit) -> None:
    await kit.see(S.ENVIADO)
    p = await kit.only()
    await kit.service.forget(p.id)
    await kit.service.record(
        [Sighting("gmail", S.ENVIADO, NOW, code=f"CD{i:09d}BR") for i in range(200)]
    )
    with pytest.raises(ToolArgumentError, match="cheia"):
        await kit.service.track(CODE)
    assert [q.removed_at for q in await kit.store.all() if q.id == p.id] == [NOW]


async def test_a_forgotten_link_is_just_removed(kit: Kit) -> None:
    p = await kit.service.track("https://loja.test/r")
    await kit.service.forget(p.id)
    assert await kit.store.all() == ()


async def test_delivered_leaves_the_list_after_14_days_and_the_file_after_60(kit: Kit) -> None:
    await kit.see(S.ENTREGUE)
    kit.now = NOW + 14 * DAY - HOUR
    assert len(await kit.service.visible()) == 1
    kit.now = NOW + 14 * DAY
    assert await kit.service.visible() == ()
    kit.now = NOW + 60 * DAY
    await kit.service.refresh()
    assert await kit.store.all() == ()


async def test_visible_is_closest_to_arriving_first(kit: Kit) -> None:
    for i, status in enumerate((S.ENTREGUE, S.PEDIDO, S.EM_TRANSITO, S.SAIU_PARA_ENTREGA)):
        await kit.see(status, code=f"AB{i:09d}BR")
    assert [p.status for p in await kit.service.visible()] == [
        S.SAIU_PARA_ENTREGA,
        S.EM_TRANSITO,
        S.PEDIDO,
        S.ENTREGUE,
    ]


async def test_refresh_speaks_late_and_quiet_without_any_source(kit: Kit) -> None:
    await kit.see(S.ENVIADO, eta=date(2026, 12, 24))
    kit.now = NOW + 8 * DAY
    await kit.service.refresh()
    assert await kit.kinds() == ["late", "quiet"]
    before = kit.store.writes
    await kit.service.refresh()
    assert kit.store.writes == before


async def test_a_failing_source_changes_nothing_and_keeps_its_last_good_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.application.parcels.SOURCE_TIMEOUT", 0.05)
    good, bad, slow = Source("a"), Source("b"), Source("c")
    kit = Kit(tmp_path, good, bad, slow)
    assert [(s.name, s.ok, s.checked_at) for s in kit.service.sources()] == [
        ("a", True, None),
        ("b", True, None),
        ("c", True, None),
    ]
    await kit.service.track(CODE)
    await kit.service.refresh()
    kit.now = NOW + HOUR
    good.found = [Sighting("a", S.EM_TRANSITO, kit.now, code=CODE)]
    bad.error = ParcelSourceError("down")
    slow.hang = True
    await kit.service.refresh()
    assert [(s.name, s.ok, s.checked_at) for s in kit.service.sources()] == [
        ("a", True, NOW + HOUR),
        ("b", False, NOW),
        ("c", False, NOW),
    ]
    assert (await kit.only()).status is S.EM_TRANSITO
    assert [p.code for p in good.asked[-1]] == [CODE]
    assert CODE not in str(kit.log.events)


async def test_the_owner_refreshes_once_a_minute(tmp_path: Path) -> None:
    source = Source()
    kit = Kit(tmp_path, source)
    await kit.service.refresh()  # the loop's does not count
    await kit.service.refresh_now()
    kit.now = NOW + timedelta(seconds=59)
    with pytest.raises(ParcelTooSoonError):
        await kit.service.refresh_now()
    kit.now = NOW + timedelta(seconds=60)
    await kit.service.refresh_now()
    assert len(source.asked) == 3


async def test_one_refresh_at_a_time(tmp_path: Path) -> None:
    running: list[int] = []
    seen: list[int] = []

    class Slow(Source):
        async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
            running.append(1)
            seen.append(len(running))
            await asyncio.sleep(0.01)
            running.pop()
            return []

    kit = Kit(tmp_path, Slow())
    await asyncio.gather(kit.service.refresh(), kit.service.refresh_now())
    assert seen == [1, 1]


async def test_the_loop_logs_and_goes_on(kit: Kit) -> None:
    waits: list[float] = []

    async def broken() -> None:
        raise OSError("disk")

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError

    kit.service.refresh = broken  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await run_parcels(kit.service, kit.log, sleep=sleep)
    assert waits == [1800, 1800]
    assert kit.log.names().count("parcels.loop_failed") == 2


async def test_menos_disso_silences_parcels_and_they_do_not_count(tmp_path: Path) -> None:
    desk = NoticeDesk(
        InMemoryState(), lambda: NOW, None, talking=lambda: False, away=_home, focused=None
    )
    kit = Kit(tmp_path, muted=lambda: desk.is_muted(PARCEL_KIND))
    hub = ReminderHub(kit.reminders, SilentSpeech(), InMemoryCalendar(), kit.log, desk=desk)
    await kit.see(S.SAIU_PARA_ENTREGA)
    (notice,) = await kit.reminders.all()
    assert not notice.is_owned
    assert notice_class(notice) is NoticeClass.SCHEDULED
    await desk.missed(notice)
    assert (await desk.missed_items())[0].kind == PARCEL_KIND
    await hub.ack(notice.id)
    assert await desk.last_kind() == PARCEL_KIND
    assert (await desk.context()).spontaneous_today == 0
    await Quiet(desk).execute({"mode": "menos"}, "k")
    await kit.see(S.ENTREGUE, at=NOW)
    assert await kit.reminders.all() == ()


async def _home() -> bool:
    return False


async def test_away_the_phone_gets_it_and_menos_disso_still_reaches(tmp_path: Path) -> None:
    async def away() -> bool:
        return True

    desk = NoticeDesk(InMemoryState(), lambda: NOW, None, talking=lambda: False, away=away)
    kit = Kit(tmp_path)
    phone = RecordingPush()
    hub = ReminderHub(
        kit.reminders, SilentSpeech(), InMemoryCalendar(), kit.log, desk=desk, phone=phone
    )
    await kit.see(S.SAIU_PARA_ENTREGA)
    await hub.tick(NOW)
    assert await kit.reminders.all() == ()
    assert await desk.last_kind() == PARCEL_KIND


LINK = "https://loja.test/r/1"


class Links(ParcelLinkPort):
    name = "link"

    def __init__(self, answer: str | Exception = "") -> None:
        self.answer = answer
        self.hang = False
        self.probed: list[str] = []
        self.during: Callable[[], Awaitable[object]] | None = None

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        return ()

    async def probe(self, url: str) -> str:
        self.probed.append(url)
        if self.during:
            await self.during()
        if self.hang:
            await asyncio.sleep(60)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


async def test_a_link_is_read_once_when_added(tmp_path: Path) -> None:
    links = Links()
    kit = Kit(tmp_path, links)
    added = await kit.service.track(LINK)
    assert (links.probed, added.note) == ([LINK], "")
    await kit.service.track(CODE)
    assert links.probed == [LINK]


async def test_a_link_that_must_not_be_opened_is_refused(tmp_path: Path) -> None:
    kit = Kit(tmp_path, Links(UnsafeUrlError("10.0.0.1 is private")))
    with pytest.raises(ToolArgumentError) as caught:
        await kit.service.track(LINK)
    assert str(caught.value) == "não abro esse link: ele não leva a uma página pública"
    assert await kit.store.all() == ()


async def test_a_page_that_cannot_be_read_is_listed_with_a_note_not_kept(tmp_path: Path) -> None:
    kit = Kit(tmp_path, Links(UNREADABLE_PAGE))
    assert (await kit.service.track(LINK)).note == UNREADABLE_PAGE
    assert (await kit.only()).note == ""


@pytest.mark.parametrize("failure", ["hang", "bug"])
async def test_the_reading_at_add_time_is_bounded_and_guarded(tmp_path: Path, failure: str) -> None:
    links = Links(RuntimeError(LINK) if failure == "bug" else "")
    links.hang = failure == "hang"
    kit = Kit(tmp_path, links, probe_seconds=0.05)
    async with asyncio.timeout(1):
        assert (await kit.service.track(LINK)).note == UNREADABLE_PAGE
    assert LINK not in repr(kit.log.events)


async def test_the_page_is_read_outside_the_lock(tmp_path: Path) -> None:
    links = Links()
    kit = Kit(tmp_path, links)
    links.during = lambda: kit.see(S.ENVIADO)
    async with asyncio.timeout(1):
        await kit.service.track(LINK)
    assert len(await kit.store.all()) == 2


async def test_a_links_news_never_creates_a_parcel(kit: Kit) -> None:
    """Deleted while its page was being read, it must not come back."""
    p = await kit.service.track(LINK)
    await kit.service.forget(p.id)
    await kit.service.record([Sighting("link", S.ENTREGUE, NOW, url=LINK)])
    assert await kit.store.all() == ()
    assert await kit.reminders.all() == ()


async def test_a_page_changes_only_its_own_parcel(kit: Kit) -> None:
    mine = await kit.service.track(LINK)
    await kit.see(S.EM_TRANSITO)
    await kit.service.record([Sighting("link", S.ENTREGUE, NOW, url=LINK)])
    by_id = {p.id: p for p in await kit.store.all()}
    assert by_id[mine.id].status is S.ENTREGUE
    assert [p.status for i, p in by_id.items() if i != mine.id] == [S.EM_TRANSITO]


# ── old mail read for the first time ──


async def test_silent_news_marks_what_is_already_true_without_a_word(kit: Kit) -> None:
    await kit.see(S.ENTREGUE, silent=True)
    assert await kit.kinds() == []
    assert "delivered" in (await kit.only()).announced


@pytest.mark.parametrize("status", [S.PROBLEMA, S.ENVIADO])
async def test_silent_news_hushes_problem_and_late(kit: Kit, status: S) -> None:
    await kit.see(status, silent=True, eta=NOW.date() - 3 * DAY)
    await kit.service.refresh()
    assert await kit.kinds() == []


async def test_silent_news_still_says_it_left_for_delivery_today(kit: Kit) -> None:
    await kit.see(S.SAIU_PARA_ENTREGA, at=NOW - HOUR, silent=True)
    assert await kit.kinds() == ["out"]


async def test_news_after_silent_news_is_spoken(kit: Kit) -> None:
    await kit.see(S.ENVIADO, at=NOW - 3 * DAY, silent=True)
    await kit.see(S.ENTREGUE)
    assert await kit.kinds() == ["delivered"]


async def test_loud_news_in_the_same_batch_wins_over_silent(kit: Kit) -> None:
    await kit.service.track(CODE)
    await kit.service.record(
        [
            Sighting("gmail", S.ENVIADO, NOW - 2 * HOUR, code=CODE, silent=True),
            Sighting("tracker", S.ENTREGUE, NOW - HOUR, code=CODE),
        ]
    )
    assert await kit.kinds() == ["delivered"]


async def test_silent_news_that_moves_nothing_does_not_hush_loud_status(kit: Kit) -> None:
    await kit.service.track(CODE)
    await kit.service.record(
        [
            Sighting("tracker", S.ENTREGUE, NOW - 2 * HOUR, code=CODE),
            Sighting("gmail", S.ENVIADO, NOW - HOUR, code=CODE, silent=True),
        ]
    )
    assert await kit.kinds() == ["delivered"]


async def test_a_source_that_follows_no_code_is_not_followed(tmp_path: Path) -> None:
    class Mail(Source):
        follows_codes = False

    assert not Kit(tmp_path, Mail("gmail")).service.followed
    assert Kit(tmp_path, Mail("gmail"), Source()).service.followed
