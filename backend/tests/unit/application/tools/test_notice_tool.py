from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from app.adapters.memory.in_memory_state import InMemoryState
from app.application.focus import Focus
from app.application.notice_desk import NoticeDesk
from app.application.tools.notices import Quiet
from app.domain.exceptions import ToolArgumentError
from app.domain.reminders import Reminder, ReminderKind
from tests.fakes.logger import RecordingLogger
from tests.unit.application.test_briefing import MemReminders

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class World:
    def __init__(self, window: tuple[time, time] | None = None) -> None:
        self.now = NOW

        async def away() -> bool:
            return False

        self.desk = NoticeDesk(
            InMemoryState(), lambda: self.now, window, talking=lambda: False, away=away
        )
        self.focus = Focus(
            InMemoryState(),
            lambda: self.now,
            reminders=MemReminders(),
            log=RecordingLogger(),
        )
        self.tool = Quiet(self.desk, self.focus)

    async def say(self, mode: str) -> str:
        return await self.tool.execute({"mode": mode}, "k")


@pytest.mark.unit
async def test_quieto_silences_until_five() -> None:
    w = World()
    assert await w.say("quieto") == "Certo, fico quieto até as 5."
    assert (await w.desk.context()).quiet
    w.now = NOW + timedelta(hours=17)
    assert not (await w.desk.context()).quiet


@pytest.mark.unit
async def test_normal_mentions_what_was_held_only_when_there_is_something() -> None:
    w = World()
    await w.say("quieto")
    assert await w.say("normal") == "Pode deixar, voltei a falar."
    await w.say("quieto")
    await w.desk.hold("brief-1")
    reply = await w.say("normal")
    assert reply == (
        "Pode deixar, voltei a falar. Segurei alguns avisos: "
        "pergunte se tem algo que você deva saber."
    )
    assert not (await w.desk.context()).quiet


@pytest.mark.unit
async def test_normal_inside_the_quiet_hours_says_until_when() -> None:
    w = World((time(11), time(13, 30)))
    reply = "O dia quieto acabou, mas o horário de silêncio segue até às 13 e 30."
    assert await w.say("normal") == reply
    await w.say("quieto")
    await w.desk.hold("brief-1")
    assert await w.say("normal") == (
        f"{reply} Segurei alguns avisos: pergunte se tem algo que você deva saber."
    )
    w.now = NOW + timedelta(hours=2)
    assert await w.say("normal") == "Pode deixar, voltei a falar."


@pytest.mark.unit
@pytest.mark.parametrize("at", [time(23, 30), time(6, 30)])
async def test_quiet_hours_across_midnight_end_ahead_of_now(at: time) -> None:
    w = World((time(23), time(7)))
    w.now = datetime.combine(NOW.date(), at, UTC)
    end = w.desk.quiet_hours_end()
    assert end is not None
    assert timedelta() < end - w.now <= timedelta(hours=8)
    assert end.time() == time(7)


@pytest.mark.unit
async def test_menos_mutes_the_last_spontaneous_kind() -> None:
    w = World()
    assert await w.say("menos") == "Ainda não puxei nenhum assunto por conta própria."
    await w.desk.delivered(Reminder("auto-rain-1", "x", NOW, ReminderKind.REMINDER))
    assert await w.say("menos") == "Certo, não falo mais disso por 30 dias."
    assert await w.desk.is_muted("rain")


@pytest.mark.unit
async def test_unknown_mode_is_refused() -> None:
    with pytest.raises(ToolArgumentError):
        await World().say("alto")


@pytest.mark.unit
def test_spec_is_one_enum_in_the_agenda() -> None:
    spec = World().tool.spec
    assert (spec.name, spec.segment) == ("quiet", "agenda")
    assert spec.parameters["required"] == ["mode"]


@pytest.mark.unit
async def test_normal_ends_a_running_focus() -> None:
    w = World()
    await w.focus.start(25)
    assert await w.say("normal") == "Pode deixar, voltei a falar."
    assert await w.focus.until() is None


@pytest.mark.unit
async def test_normal_in_quiet_hours_does_not_claim_a_quiet_day_when_only_focus_ran() -> None:
    w = World((time(11), time(13, 30)))
    await w.focus.start(25)
    assert await w.say("normal") == (
        "O foco acabou, mas o horário de silêncio segue até às 13 e 30."
    )


@pytest.mark.unit
@pytest.mark.parametrize("mode", ["quieto", "menos"])
async def test_the_other_modes_leave_focus_alone(mode: str) -> None:
    w = World()
    until = await w.focus.start(25)
    await w.say(mode)
    assert await w.focus.until() == until
