from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_state import JsonState
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.silent_speech import SilentSpeech
from app.application.focus import Focus
from app.application.notice_desk import NoticeDesk
from app.application.reminder_hub import ReminderHub, ReminderListener
from app.domain.phrases import PHRASES, Phrases
from app.domain.reminders import Reminder, ReminderKind
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
END = NOW + timedelta(minutes=25)


class Device(ReminderListener):
    def __init__(self) -> None:
        self.said: list[str] = []

    async def push(self, reminder: Reminder, audio: bytes) -> None:
        self.said.append(reminder.text)


async def _no() -> bool:
    return False


class World:
    def __init__(self, tmp_path: Path) -> None:
        self.path = tmp_path
        self.now = NOW
        self.log = RecordingLogger()
        self.device = Device()
        self.boot()

    def boot(self) -> None:
        """A process start: everything is rebuilt from the files."""
        phrases = Phrases(lambda _n: 0)

        def clock() -> datetime:
            return self.now

        self.store = JsonReminderStore(self.path / "r.json")
        state = JsonState(self.path / "state")
        self.focus = Focus(state, clock, reminders=self.store, log=self.log, phrases=phrases)
        desk = NoticeDesk(state, clock, None, talking=lambda: False, away=_no, focused=self.focused)
        self.hub = ReminderHub(
            self.store,
            SilentSpeech(),
            InMemoryCalendar(),
            self.log,
            desk=desk,
            phrases=phrases,
        )
        self.hub.attach(self.device)

    async def focused(self) -> bool:
        return await self.focus.until() is not None

    async def tick(self) -> None:
        await self.hub.tick(self.now)

    async def put(self, rid: str, text: str, kind: ReminderKind = ReminderKind.REMINDER) -> None:
        await self.store.put(Reminder(rid, text, self.now, kind))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


DONE = PHRASES["focus_done"][0]


async def test_start_stop_and_the_end_line(world: World) -> None:
    assert await world.focus.until() is None
    assert await world.focus.start(25) == END
    assert await world.focus.until() == END
    (line,) = await world.store.all()
    assert (line.id.startswith("focus-"), line.text, line.at) == (True, DONE, END)
    assert await world.focus.stop()
    assert await world.focus.until() is None
    assert await world.store.all() == ()
    assert not await world.focus.stop()


async def test_a_new_start_replaces_the_running_one(world: World) -> None:
    await world.focus.start(25)
    await world.focus.start(50)
    (line,) = await world.store.all()
    assert line.at == NOW + timedelta(minutes=50)
    assert await world.focus.until() == line.at


async def test_focus_survives_a_restart(world: World) -> None:
    await world.focus.start(25)
    world.boot()
    assert await world.focus.until() == END


async def test_an_alarm_rings_in_focus_and_the_rest_waits(world: World) -> None:
    await world.focus.start(25)
    await world.put("brief-1", "Resumo")
    await world.put("a1", "Acordar", ReminderKind.ALARM)
    await world.tick()
    assert world.device.said == ["Acordar"]


@pytest.mark.parametrize("held", [("Resumo",), ("Resumo", "Bloco")])
async def test_the_end_line_goes_first_then_what_was_held(
    world: World, held: tuple[str, ...]
) -> None:
    await world.focus.start(25)
    for i, text in enumerate(held):
        await world.put(f"brief-{i}", text)
    await world.tick()
    world.now = END
    await world.tick()
    assert world.device.said[0] == DONE
    assert len(world.device.said) == 2
    assert all(text in world.device.said[1] for text in held)


@pytest.mark.parametrize(("late", "spoken"), [(9, [DONE]), (10, [])])
async def test_a_focus_that_ended_while_the_server_was_off(
    world: World, late: int, spoken: list[str]
) -> None:
    await world.focus.start(25)
    world.now = END + timedelta(minutes=late)
    world.boot()
    assert await world.focus.until() is None
    await world.tick()
    assert world.device.said == spoken


async def test_unreadable_state_means_no_focus(world: World) -> None:
    (world.path / "state").mkdir()
    (world.path / "state" / "focus.json").write_text('{"until": "soon"}')
    assert await world.focus.until() is None
    assert "focus.read_failed" in world.log.names()


async def test_the_end_line_never_goes_before_an_earlier_alarm(world: World) -> None:
    await world.focus.start(25)
    world.now = END - timedelta(seconds=1)
    await world.store.put(Reminder("a1", "Acordar", world.now, ReminderKind.ALARM))
    world.now = END
    await world.tick()
    assert world.device.said == ["Acordar", DONE]


async def test_ending_early_skips_the_end_line_but_says_what_was_held(world: World) -> None:
    await world.focus.start(25)
    await world.put("brief-0", "Resumo")
    await world.put("brief-1", "Bloco")
    await world.tick()
    await world.focus.stop()
    await world.tick()
    (said,) = world.device.said
    assert "Resumo" in said
    assert "Bloco" in said
