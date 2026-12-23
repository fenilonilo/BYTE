from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_diary import InMemoryDiary
from app.adapters.memory.in_memory_lists import InMemoryLists
from app.adapters.memory.in_memory_state import InMemoryState
from app.application.questions import NO_QUESTION, Question, Questions
from app.application.tools.diary import WriteDiary
from app.domain.exceptions import DiaryError, ListError, StateError, ToolArgumentError
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.domain.diary import DiaryEntry
    from app.domain.lists import ListItem

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 21, 0, tzinfo=UTC)
SAVED = "Guardei no diário."


class World:
    def __init__(
        self, lists: InMemoryLists | None = None, *, configured: bool = True, state: object = None
    ) -> None:
        self.log = RecordingLogger()
        self.diary = InMemoryDiary()
        self.lists = lists or InMemoryLists(("compras", "Minhas tarefas"))
        self.questions = Questions(state or InMemoryState(), lambda: NOW)  # pyright: ignore[reportArgumentType]
        self.tool = WriteDiary(
            self.diary,
            lambda: NOW,
            self.log,
            questions=self.questions,
            lists=self.lists if configured else None,
        )

    async def write(self, key: str = "k", **args: object) -> str:
        return await self.tool.execute({"text": "dia cheio", "summary": "cheio", **args}, key)

    async def entries(self) -> tuple[DiaryEntry, ...]:
        return await self.diary.list(NOW - timedelta(days=1))

    async def titles(self) -> list[str]:
        return [i.title for i in await self.lists.items("Minhas tarefas")]


async def test_keeps_the_words_and_answers_one_short_sentence() -> None:
    w = World()
    assert await w.write() == SAVED
    (e,) = await w.entries()
    assert (e.at, e.text, e.summary) == (NOW, "dia cheio", "cheio")
    assert await w.questions.pending() is None


async def test_cuts_to_the_limits_and_drops_control_characters() -> None:
    w = World()
    await w.write(text="a\nb\x00c\ud800" + "x" * 5000, summary="s\t" + "y" * 200)
    (e,) = await w.entries()
    assert e.text.startswith("a b c x")
    assert len(e.text) == 4000
    assert e.summary.startswith("s y")
    assert len(e.summary) == 120


async def test_a_missing_summary_falls_back_to_the_text() -> None:
    w = World()
    await w.tool.execute({"text": "z" * 300}, "k")
    assert (await w.entries())[0].summary == "z" * 120


@pytest.mark.parametrize("text", [None, "", "  \x00 "])
async def test_no_text_is_refused(text: str | None) -> None:
    with pytest.raises(ToolArgumentError):
        await World().write(text=text)


async def test_the_same_call_stores_once_and_a_reused_call_id_keeps_both() -> None:
    w = World()
    await w.write("call-0")
    await w.write("call-0")
    assert len(await w.entries()) == 1
    await w.write("call-0", text="outra coisa")
    assert len(await w.entries()) == 2


async def test_a_yes_adds_every_task_and_the_question_names_three() -> None:
    w = World()
    tasks = ["comprar pão e leite", "ligar", "pagar", "estudar", "x" * 200]
    assert await w.write(tasks=tasks) == (
        f"{SAVED} Achei 5 tarefas: comprar pão e leite, ligar, pagar e mais 2. Coloco na lista?"
    )
    assert await w.titles() == []
    assert await w.questions.answer("sim") == "Coloquei 5 tarefas na lista."
    assert await w.titles() == [*tasks[:4], "x" * 120]
    assert await w.questions.answer("sim") == NO_QUESTION


async def test_ten_at_most_and_bad_ones_are_dropped() -> None:
    w = World()
    reply = await w.write(tasks=["", 3, None, "a\nb", *[f"t{i}" for i in range(20)]])
    assert "Achei 10 tarefas: a b, t0, t1 e mais 7." in reply
    assert await w.write("k2", text="outro", tasks="não é lista") == SAVED


async def test_one_task_and_a_no() -> None:
    w = World()
    assert await w.write(tasks=["ligar"]) == f"{SAVED} Achei 1 tarefa: ligar. Coloco na lista?"
    assert await w.questions.answer("não") == "Certo, não coloquei na lista."
    assert await w.titles() == []


async def test_reports_what_failed_and_skips_what_is_already_there() -> None:
    class Flaky(InMemoryLists):
        async def add(self, list_title: str, title: str) -> ListItem:
            if title == "pagar":
                raise ListError("down")
            return await super().add(list_title, title)

    w = World(Flaky(("Minhas tarefas",)))
    await w.lists.add("Minhas tarefas", "Ligar")
    await w.write(tasks=["ligar", "pagar", "estudar"])
    assert await w.questions.answer("sim") == (
        "Coloquei 1 tarefa na lista. 1 já estava. Não consegui: pagar."
    )
    assert await w.titles() == ["Ligar", "estudar"]
    assert await w.questions.pending() is None
    assert ("warning", "diary.tasks_failed", {"error": "ListError", "count": 1}) in w.log.events
    assert "pagar" not in str(w.log.events)


@pytest.mark.parametrize("titles", [(), ("compras",)], ids=["none", "no-tasks-list"])
async def test_no_to_do_list_is_said_and_closes_the_question(titles: tuple[str, ...]) -> None:
    w = World(InMemoryLists(titles))
    await w.write(tasks=["ligar"])
    assert await w.questions.answer("sim") == (
        "Não consegui abrir a lista de tarefas; nada foi colocado."
    )
    assert ("warning", "diary.list_failed", {"error": "ToolArgumentError"}) in w.log.events
    assert await w.questions.pending() is None


async def test_without_lists_it_does_not_ask() -> None:
    w = World(configured=False)
    assert await w.write(tasks=["ligar"]) == SAVED
    assert await w.questions.pending() is None


async def test_a_question_that_cannot_be_kept_does_not_lose_the_entry() -> None:
    class Broken(InMemoryState):
        async def write(self, key: str, value: Mapping[str, object]) -> None:
            raise StateError("disk")

    w = World(state=Broken())
    assert await w.write(tasks=["ligar"]) == f"{SAVED} Não consegui anotar a pergunta das tarefas."
    assert len(await w.entries()) == 1
    assert ("warning", "diary.question_failed", {"error": "StateError"}) in w.log.events


async def test_the_tasks_are_added_at_once_and_a_repeated_one_once() -> None:
    class Gate(InMemoryLists):
        waiting = asyncio.Event()
        started = 0

        async def add(self, list_title: str, title: str) -> ListItem:
            self.started += 1
            if self.started == 3:
                self.waiting.set()
            await self.waiting.wait()  # one at a time would never get here three times
            return await super().add(list_title, title)

    w = World(Gate(("tarefas",)))
    await w.write(tasks=["a", "b", "A", "c"])
    reply = await asyncio.wait_for(w.questions.answer("sim"), 1)
    assert reply == "Coloquei 3 tarefas na lista. 1 já estava."


async def test_a_diary_that_cannot_write_asks_nothing() -> None:
    class Full(InMemoryDiary):
        async def add(self, entry: DiaryEntry) -> None:
            raise DiaryError("não consegui gravar o diário")

    w = World()
    w.tool = WriteDiary(Full(), lambda: NOW, w.log, questions=w.questions, lists=w.lists)
    with pytest.raises(DiaryError):
        await w.write(tasks=["ligar"])
    assert await w.questions.pending() is None


async def test_the_diary_question_replaces_the_open_one() -> None:
    w = World()
    other = Question("auto-study-1", "Terminou?", ("sim", "não"))
    await w.questions.ask("study", other, {})
    await w.questions.delivered(other.id)
    await w.write(tasks=["ligar"])
    pending = await w.questions.pending()
    assert pending is not None
    assert pending.id.startswith("diary-")


def test_spec() -> None:
    spec = World().tool.spec
    assert (spec.name, spec.segment) == ("write_diary", "agenda")
    assert spec.parameters["required"] == ["text", "summary"]
