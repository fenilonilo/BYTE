from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_state import JsonState
from app.api.deps import (
    get_notice_desk,
    get_questions,
    get_reminder_hub,
    get_reminder_store,
    get_runner,
)
from app.application.prompts import stored_question_line
from app.application.questions import NO_QUESTION, Question, Questions
from app.application.tools.questions import AnswerQuestion
from app.domain.exceptions import StateError, ToolArgumentError
from app.domain.reminders import Reminder, ReminderKind
from tests.fakes.live import LiveWorld, eventually
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN, World as ChatWorld, text_turn

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
QUARTER = timedelta(minutes=15)
STUDY = Question("auto-study-1", "Terminou o bloco de estudo?", ("sim", "não"))
BILL = Question("auto-bill-1", "Pagou a luz?", ("paguei", "ainda não"))


class World:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.now = NOW
        self.answered: list[tuple[Mapping[str, object], str]] = []
        self.boot()

    def boot(self, *, register: bool = True) -> None:
        self.state = JsonState(self.tmp_path)
        self.questions = Questions(self.state, lambda: self.now)
        if register:
            self.questions.register("study", self.handle)
            self.questions.register("bill", self.handle)

    async def handle(self, data: Mapping[str, object], option: str) -> str:
        self.answered.append((data, option))
        return "Anotado."

    async def deliver(self, question: Question, kind: str = "study") -> None:
        await self.questions.ask(kind, question, {"id": 7})
        await self.questions.delivered(question.id)


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.mark.unit
async def test_nothing_is_pending_before_it_is_delivered(w: World) -> None:
    await w.questions.ask("study", STUDY, {})
    assert await w.questions.pending() is None
    assert await w.questions.answer("sim") == NO_QUESTION


@pytest.mark.unit
async def test_the_15_minutes_start_at_delivery_and_end(w: World) -> None:
    await w.questions.ask("study", STUDY, {})
    w.now += timedelta(hours=2)
    await w.questions.delivered(STUDY.id)
    w.now += QUARTER - MINUTE
    await w.questions.delivered(STUDY.id)  # a second ack must not start them again
    assert await w.questions.pending() == STUDY
    w.now += MINUTE
    assert await w.questions.pending() is None
    assert await w.questions.answer("sim") == NO_QUESTION
    assert w.answered == []


@pytest.mark.unit
async def test_an_answer_survives_a_restart_and_clears_the_question(w: World) -> None:
    await w.deliver(STUDY)
    w.boot()
    assert await w.questions.answer(" SIM ") == "Anotado."
    assert w.answered == [({"id": 7}, "sim")]
    assert await w.questions.pending() is None
    assert await w.questions.answer("sim") == NO_QUESTION


@pytest.mark.unit
async def test_an_unknown_option_names_the_valid_ones(w: World) -> None:
    await w.deliver(STUDY)
    with pytest.raises(ToolArgumentError, match="sim, não"):
        await w.questions.answer("talvez")
    assert await w.questions.pending() == STUDY


@pytest.mark.unit
async def test_the_newer_delivery_drops_the_older(w: World) -> None:
    await w.questions.ask("study", STUDY, {})
    await w.questions.ask("bill", BILL, {})
    await w.questions.delivered(STUDY.id)
    w.now += MINUTE
    await w.questions.delivered(BILL.id)
    assert await w.questions.pending() == BILL
    await w.questions.answer("paguei")
    assert await w.questions.pending() is None


@pytest.mark.unit
async def test_a_failed_handler_keeps_the_question(w: World) -> None:
    calls = 0

    async def flaky(data: Mapping[str, object], option: str) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise StateError("disk")
        return "Anotado."

    w.questions.register("study", flaky)
    await w.deliver(STUDY)
    with pytest.raises(StateError):
        await w.questions.answer("sim")
    assert await w.questions.answer("sim") == "Anotado."


@pytest.mark.unit
async def test_a_question_without_a_handler_is_dropped(w: World) -> None:
    await w.deliver(STUDY)
    w.boot(register=False)
    assert await w.questions.pending() is None
    assert await w.questions.answer("sim") == NO_QUESTION
    w.boot()
    assert await w.questions.pending() is None


@pytest.mark.unit
async def test_two_answers_at_once_run_the_handler_once(w: World) -> None:
    gate = asyncio.Event()

    async def slow(data: Mapping[str, object], option: str) -> str:
        await gate.wait()
        return await w.handle(data, option)

    w.questions.register("study", slow)
    await w.deliver(STUDY)
    both = asyncio.gather(w.questions.answer("sim"), w.questions.answer("sim"))
    await asyncio.sleep(0.01)
    gate.set()
    assert await both == ["Anotado.", NO_QUESTION]


@pytest.mark.unit
async def test_a_question_delivered_while_a_handler_runs_stays(w: World) -> None:
    async def asks_on(data: Mapping[str, object], option: str) -> str:
        await w.deliver(BILL, "bill")  # would deadlock if the handler ran under the state lock
        return "Anotado."

    w.questions.register("study", asks_on)
    await w.deliver(STUDY)
    await asyncio.wait_for(w.questions.answer("sim"), 1)
    assert await w.questions.pending() == BILL


@pytest.mark.unit
async def test_undelivered_questions_older_than_a_day_are_purged(w: World) -> None:
    await w.questions.ask("study", STUDY, {})
    w.now += timedelta(hours=25)
    await w.questions.ask("bill", BILL, {})
    await w.questions.delivered(STUDY.id)
    assert await w.questions.pending() is None


@pytest.mark.unit
async def test_the_tool_applies_the_answer(w: World) -> None:
    await w.deliver(STUDY)
    tool = AnswerQuestion(w.questions)
    assert (tool.spec.name, tool.spec.segment) == ("answer_question", "agenda")
    assert await tool.execute({"answer": "não"}, "k") == "Anotado."
    with pytest.raises(ToolArgumentError):
        await tool.execute({}, "k")


@pytest.mark.unit
async def test_the_prompt_line_names_the_question_and_its_options(w: World) -> None:
    assert await stored_question_line(None, RecordingLogger()) == ""
    assert await stored_question_line(w.questions, RecordingLogger()) == ""
    await w.deliver(STUDY)
    assert await stored_question_line(w.questions, RecordingLogger()) == (
        'Você perguntou ao dono: "Terminou o bloco de estudo?". Se a fala dele responder a isso, '
        "chame answer_question com uma destas: sim, não."
    )


@pytest.mark.unit
async def test_a_broken_state_costs_only_the_line(tmp_path: Path) -> None:
    class Broken(JsonState):
        async def read(self, key: str) -> dict[str, object]:
            raise StateError("disk")

    log = RecordingLogger()
    assert await stored_question_line(Questions(Broken(tmp_path), lambda: NOW), log) == ""
    (tmp_path / "questions.json").write_text('{"items": []}', encoding="utf-8")
    assert await stored_question_line(Questions(JsonState(tmp_path), lambda: NOW), log) == ""
    assert log.names() == ["questions.read_failed"] * 2


@pytest.mark.unit
async def test_chat_carries_the_line_only_without_an_action_to_confirm(w: World) -> None:
    await w.deliver(STUDY)
    chat = ChatWorld([text_turn("ok"), text_turn("ok")], questions=w.questions)
    await chat.chat.execute("c1", "oi", None)
    system = chat.model.calls[0][0][0].content
    assert 'Você perguntou ao dono: "Terminou o bloco de estudo?"' in system
    assert "answer_question" in [t.name for t in chat.model.calls[0][1]]

    chat.pending.create("c1", "delete_event", "{}", "Apagar?", "k")
    await chat.chat.execute("c1", "sim", None)  # this "sim" answers the confirmation only
    system = chat.model.calls[1][0][0].content
    assert "confirm_action" in system
    assert "Você perguntou" not in system


@pytest.mark.unit
async def test_a_live_session_starts_with_the_line(w: World) -> None:
    await w.deliver(STUDY)
    live = LiveWorld(questions=w.questions)
    task = live.start()
    await eventually(lambda: bool(live.transport.sent("ready")))
    live.transport.disconnect()
    await asyncio.wait_for(task, timeout=1)
    assert live.adapter.opened_with is not None
    instructions, tools = live.adapter.opened_with
    assert "chame answer_question com uma destas: sim, não." in instructions
    assert "answer_question" in [t.name for t in tools]


@pytest.mark.unit
def test_the_app_wires_the_hub_and_the_tool_to_one_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    hub = get_reminder_hub()
    assert hub._asked == get_questions().delivered  # pyright: ignore[reportPrivateUsage]
    assert "answer_question" in [t.name for t in get_runner().specs("agenda")]


@pytest.mark.unit
async def test_a_question_asked_in_conversation_drops_the_others_and_their_reminders(
    w: World,
) -> None:
    dropped: list[str] = []

    async def forget(reminder_id: str) -> None:
        dropped.append(reminder_id)

    w.questions = Questions(w.state, lambda: w.now, forget=forget)
    w.questions.register("study", w.handle)
    w.questions.register("bill", w.handle)
    await w.deliver(STUDY)
    await w.questions.ask("study", Question("auto-held-1", "Outra?", ("sim",)), {})
    await w.questions.ask_now("bill", BILL, {"id": 9})
    assert await w.questions.pending() == BILL
    assert sorted(dropped) == ["auto-held-1", STUDY.id]
    await w.questions.ask_now("bill", BILL, {"id": 9})  # a repeat must not drop its own
    assert len(dropped) == 2
    assert await w.questions.answer("paguei") == "Anotado."
    assert w.answered == [({"id": 9}, "paguei")]


@pytest.mark.unit
async def test_the_app_drops_the_stored_reminder_and_its_held_mark(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    monkeypatch.setenv("BYTE_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    store, desk, questions = get_reminder_store(), get_notice_desk(), get_questions()
    await questions.ask("study", STUDY, {})
    await store.put(Reminder(STUDY.id, STUDY.text, NOW, ReminderKind.REMINDER, ask=True))
    await desk.hold(STUDY.id)
    await questions.ask_now("bill", BILL, {})
    assert await store.all() == ()
    assert await desk.held() == frozenset()
