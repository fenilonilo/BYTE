from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.application import status as status_module
from app.application.status import (
    StatusHub,
    StatusListener,
    server_trouble,
    study_streak,
)
from app.domain.exceptions import HostStatusUnavailableError
from app.domain.host_status import Disk, HostStatus
from app.domain.routine import RoutineTask
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 14, 0, tzinfo=UTC)


class Focus:
    end: datetime | None = None

    async def until(self) -> datetime | None:
        return self.end


class Screen(StatusListener):
    def __init__(self) -> None:
        self.got: list[dict[str, str | None]] = []

    async def status(self, payload: Mapping[str, str | None]) -> None:
        self.got.append(dict(payload))


class Stuck(StatusListener):
    async def status(self, payload: Mapping[str, str | None]) -> None:
        await asyncio.Event().wait()


def _idle(mood: str = "normal") -> dict[str, str | None]:
    return {"mood": mood, "focus_until": None, "attention": None}


async def test_pushes_on_connect_and_only_on_change() -> None:
    focus, screen = Focus(), Screen()
    hub = StatusHub(focus.until, lambda: NOW, RecordingLogger())
    await hub.send(screen)
    await hub.tick()
    assert screen.got == [_idle()]
    focus.end = NOW + timedelta(minutes=25)
    await hub.tick()
    await hub.tick()
    assert screen.got[1:] == [_idle() | {"focus_until": "2026-12-23T14:25:00+00:00"}]
    hub.detach(screen)
    focus.end = None
    await hub.tick()
    assert len(screen.got) == 2


async def test_a_new_screen_does_not_hide_a_change_from_the_others() -> None:
    focus, first, second = Focus(), Screen(), Screen()
    hub = StatusHub(focus.until, lambda: NOW, RecordingLogger())
    await hub.send(first)
    focus.end = NOW + timedelta(minutes=1)
    await hub.send(second)
    await hub.tick()
    assert len(first.got) == 2
    assert len(second.got) == 1


async def test_a_stuck_screen_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(status_module, "SEND_TIMEOUT", 0.01)
    log = RecordingLogger()
    hub = StatusHub(Focus().until, lambda: NOW, log)
    await asyncio.wait_for(hub.send(Stuck()), 1)
    assert "status.send_failed" in log.names()


async def test_inputs_are_cached_and_a_failing_one_is_silent() -> None:
    log = RecordingLogger()
    calls: list[str] = []
    fail = False

    async def streak() -> int:
        calls.append("streak")
        if fail:
            raise RuntimeError("notion")
        return 9

    async def trouble() -> bool:
        if fail:
            raise HostStatusUnavailableError("no file")
        return False

    hub = StatusHub(Focus().until, lambda: NOW, log, streak=streak, trouble=trouble)
    assert (await hub.current()).mood == "normal"
    assert calls == []
    await hub.refresh()
    assert (await hub.current()).mood == "orgulhoso"
    fail = True
    await hub.refresh()
    assert (await hub.current()).mood == "normal"
    assert log.names().count("status.input_failed") == 2


async def test_a_broken_focus_never_breaks_the_status() -> None:
    class Broken(Focus):
        async def until(self) -> datetime | None:
            raise OSError("disk")

    hub = StatusHub(Broken().until, lambda: NOW, RecordingLogger())
    assert (await hub.current()).payload() == _idle()


async def test_the_streak_looks_back_past_this_week() -> None:
    asked: list[tuple[date, date]] = []

    class Notion:
        async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
            asked.append((start, end))
            return tuple(
                RoutineTask(NOW.date() - timedelta(days=i), "", None, "x", "go", "Feita", "", "")
                for i in range(9)
            )

    assert await study_streak(Notion(), lambda: NOW)()  # pyright: ignore[reportArgumentType] == 9
    assert asked == [(date(2026, 12, 10), date(2026, 12, 24))]


async def test_trouble_is_the_reports_problems_and_an_unreadable_server_is_not_one() -> None:
    class Host:
        def __init__(self, pct: int | None) -> None:
            self.pct = pct

        async def read(self) -> HostStatus:
            if self.pct is None:
                raise HostStatusUnavailableError("no file")
            return HostStatus(NOW, disks=(Disk("/", self.pct),))

    assert await server_trouble(Host(99), lambda: NOW)()  # pyright: ignore[reportArgumentType]
    assert not await server_trouble(Host(10), lambda: NOW)()  # pyright: ignore[reportArgumentType]
    with pytest.raises(HostStatusUnavailableError):
        await server_trouble(Host(None), lambda: NOW)()  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    ("today", "expected"), [("Planejada", 3), ("Feita", 4)], ids=["unfinished", "finished"]
)
async def test_an_unfinished_today_does_not_end_the_streak(today: str, expected: int) -> None:
    class Notion:
        async def tasks(self, start: date, end: date) -> tuple[RoutineTask, ...]:
            return tuple(
                RoutineTask(NOW.date() - timedelta(days=n), "", None, "x", "go", status, "", "")
                for n, status in enumerate((today, "Feita", "Feita", "Feita"))
            )

    assert await study_streak(Notion(), lambda: NOW)() == expected  # pyright: ignore[reportArgumentType]


def test_focus_shows_within_seconds() -> None:
    assert status_module.PUSH_EVERY_SECONDS == 5.0
