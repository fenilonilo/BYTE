from __future__ import annotations

import pytest

from app.application.claude_bridge import ClaudeBridge
from app.application.lynus import Lynus, LynusLimits
from app.application.project_session import ProjectSession
from app.application.status import Attention, StatusHub
from tests.fakes.clock import wall
from tests.fakes.logger import RecordingLogger
from tests.fakes.terminal import FakeTerminal
from tests.unit.application.test_lynus import PROJECT, Docs, World, text, tool, until

pytestmark = pytest.mark.unit

PROMPT = {"hook_event_name": "UserPromptSubmit"}
STOP = {"hook_event_name": "Stop", "last_assistant_message": "pronto"}


def _world(turns: list[object], limits: LynusLimits | None = None) -> tuple[World, Attention]:
    w = World(turns, limits)  # pyright: ignore[reportArgumentType]
    attention = Attention()
    w.bridge = ClaudeBridge("http://x/hooks", w.log, attention=attention)
    w.session = ProjectSession(
        w.terminal, [PROJECT], ["claude"], {}, w.log, bridge=(w.bridge, "h.json")
    )
    w.lynus = Lynus(
        w.model,
        w.session,
        w.bridge,
        Docs(),
        [PROJECT],
        log=w.log,
        clock=wall,
        limits=limits or LynusLimits(paste_delay=0),
        attention=attention,
    )
    return w, attention


async def test_the_newest_wins_and_each_clears_only_its_own() -> None:
    attention = Attention()
    attention.mark("lynus")
    attention.mark("claude")
    attention.clear("lynus")
    assert attention.value == "claude"
    attention.clear()
    assert attention.value is None


async def test_the_status_carries_it() -> None:
    attention = Attention()

    async def idle() -> None:
        return None

    hub = StatusHub(idle, wall, RecordingLogger(), attention=attention)
    attention.mark("claude")
    assert (await hub.current()).payload()["attention"] == "claude"


async def test_a_finished_turn_marks_claude_until_the_next_prompt() -> None:
    attention = Attention()
    bridge = ClaudeBridge("http://x", RecordingLogger(), attention=attention)
    await bridge.hook(STOP)
    assert attention.value == "claude"
    assert await bridge.hook(PROMPT) == {}
    assert attention.value is None
    assert "UserPromptSubmit" in bridge.settings()["hooks"]  # pyright: ignore[reportOperatorIssue]


async def test_a_turn_cut_by_an_api_error_marks_claude() -> None:
    attention = Attention()
    bridge = ClaudeBridge("http://x", RecordingLogger(), attention=attention)
    assert await bridge.hook({"hook_event_name": "StopFailure"}) == {}
    assert attention.value == "claude"


async def test_a_turn_lynus_is_piloting_does_not_mark_claude() -> None:
    attention = Attention()
    bridge = ClaudeBridge("http://x", RecordingLogger(), attention=attention)

    async def pilot(question: str) -> str:
        return question

    bridge.pilot = pilot
    await bridge.hook(STOP)
    assert attention.value is None


@pytest.mark.parametrize(("prompted", "expected"), [(True, "claude"), (False, None)])
async def test_claude_dying_mid_turn_is_a_failure(prompted: bool, expected: str | None) -> None:
    attention, log = Attention(), RecordingLogger()
    bridge = ClaudeBridge("http://x", log, attention=attention)
    terminal = FakeTerminal()
    session = ProjectSession(terminal, [PROJECT], ["claude"], {}, log, bridge=(bridge, "h.json"))
    await session.open(PROJECT.name)
    if prompted:
        await bridge.hook(PROMPT)
    terminal.exit()
    await until(lambda: session.current is None)
    assert attention.value == expected


async def test_the_owner_closing_the_project_marks_nothing() -> None:
    attention, log = Attention(), RecordingLogger()
    bridge = ClaudeBridge("http://x", log, attention=attention)
    session = ProjectSession(
        FakeTerminal(), [PROJECT], ["claude"], {}, log, bridge=(bridge, "h.json")
    )
    await session.open(PROJECT.name)
    await bridge.hook(PROMPT)
    await session.close()
    assert attention.value is None


async def test_lynus_finishing_marks_it_and_starting_again_clears_it() -> None:
    w, attention = _world(
        [tool("begin_work", brief="b"), tool("finish", summary="feito"), text("e agora?")]
    )
    await w.lynus.start("Byte", "x")
    await until(lambda: bool(w.prompts()))
    await w.stop_hook("ok")
    await until(lambda: attention.value == "lynus")
    await w.lynus.start("Byte", "y")
    assert attention.value is None
    await w.close()


async def test_the_turn_limit_marks_but_the_owners_stop_does_not() -> None:
    w, attention = _world([tool("begin_work", brief="b")], LynusLimits(paste_delay=0, max_turns=0))
    await w.lynus.start("Byte", "x")
    await until(lambda: attention.value == "lynus")
    await w.close()
    w, attention = _world([text("qual?")])
    await w.lynus.start("Byte", "x")
    await w.lynus.stop()
    assert attention.value is None
    await w.close()
