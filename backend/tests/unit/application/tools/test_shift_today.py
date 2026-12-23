from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest

from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.application.tools.routine_edit import ShiftToday
from app.domain.exceptions import NothingToConfirmError, RoutineSourceError, ToolArgumentError
from app.domain.routine import RoutineTask

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 4)


def task(tid: str, start: str, status: str = "Planejada", day: date = TODAY) -> RoutineTask:
    return RoutineTask(day, start, 30, f"T{tid}", "Go", status, "", "", tid)


class Repo(InMemoryRoutine):
    def __init__(self, *tasks: RoutineTask) -> None:
        super().__init__(tasks)
        self.writes: list[tuple[str, str]] = []
        self.fails: set[str] = set()
        self.applies_before_failing = False

    async def update(self, task_id: str, **changes: object) -> None:  # type: ignore[override]
        await asyncio.sleep(0)
        self.writes.append((task_id, str(changes["start"])))
        if task_id in self.fails:
            if self.applies_before_failing:
                await super().update(task_id, start=str(changes["start"]))
            raise RoutineSourceError("timeout")
        await super().update(task_id, start=str(changes["start"]))

    def starts(self) -> dict[str, str]:
        return {i: t.start for i, t in self.items.items()}


BY_NAME = "Mova as que faltam pelo nome, porque outro atraso empurra de novo as já movidas."


def make(*tasks: RoutineTask) -> tuple[ShiftToday, Repo]:
    repo = Repo(*tasks)
    return ShiftToday(repo, repo, lambda: datetime(2026, 12, 4, 15, 0)), repo


def day() -> tuple[ShiftToday, Repo]:
    return make(
        task("a", "9:00"),  # already past
        task("b", "15:00"),  # starts now, not after
        task("c", "16:00"),
        task("d", "19:30"),
        task("e", "20:00", "Feita"),
        task("f", ""),
        task("g", "18:00", day=date(2026, 12, 5)),
    )


async def test_the_summary_counts_what_would_move() -> None:
    tool, repo = day()
    assert await tool.confirm_text({"minutes": 60}) == "Empurrar 2 tarefas de hoje em 60 minutos"
    assert repo.writes == []


async def test_only_planned_tasks_after_now_move_last_first() -> None:
    tool, repo = day()
    out = await tool.execute({"minutes": 60}, "k")
    assert out == "Empurrei 2 tarefas em 60 minutos."
    assert repo.writes == [("d", "20:30"), ("c", "17:00")]


async def test_the_same_key_never_pushes_twice() -> None:
    tool, repo = day()
    first, second = await asyncio.gather(
        tool.execute({"minutes": 60}, "k"), tool.execute({"minutes": 60}, "k")
    )
    assert first == second == "Empurrei 2 tarefas em 60 minutos."
    assert repo.starts()["c"] == "17:00"


async def test_a_write_that_applied_and_timed_out_keeps_its_target() -> None:
    tool, repo = day()
    repo.fails, repo.applies_before_failing = {"c"}, True
    out = await tool.execute({"minutes": 60}, "k")
    assert out == f"Empurrei 1 de 2 tarefas. Parei porque falhou em Tc. {BY_NAME}"
    repo.fails = set()
    assert await tool.execute({"minutes": 60}, "k") == "Empurrei 2 tarefas em 60 minutos."
    assert (repo.starts()["c"], repo.starts()["d"]) == ("17:00", "20:30")


async def test_a_failure_stops_there() -> None:
    tool, repo = day()
    repo.fails = {"d"}
    out = await tool.execute({"minutes": 60}, "k")
    assert out == "Empurrei 0 de 2 tarefas. Parei porque falhou em Td."
    assert repo.writes == [("d", "20:30")]


async def test_what_would_pass_midnight_stays_and_is_named() -> None:
    tool, repo = make(task("a", "22:59"), task("b", "23:00"))
    assert await tool.confirm_text({"minutes": 60}) == "Empurrar 1 tarefa de hoje em 60 minutos"
    out = await tool.execute({"minutes": 60}, "k")
    assert out == "Empurrei 1 tarefa em 60 minutos. Não mudei Tb: passaria da meia-noite."
    assert repo.starts() == {"a": "23:59", "b": "23:00"}


@pytest.mark.parametrize(
    ("tasks", "said"),
    [
        ((task("a", "9:00"),), "Não há tarefas de hoje para empurrar."),
        (
            (task("a", "23:30"),),
            "Não há tarefas de hoje para empurrar. Não mudei Ta: passaria da meia-noite.",
        ),
    ],
)
async def test_with_nothing_to_move_it_does_not_ask(
    tasks: tuple[RoutineTask, ...], said: str
) -> None:
    tool, _ = make(*tasks)
    with pytest.raises(NothingToConfirmError, match=said):
        await tool.confirm_text({"minutes": 60})
    assert await tool.execute({"minutes": 60}, "k") == said


@pytest.mark.parametrize("minutes", [4, 481, None, "60"])
async def test_minutes_from_5_to_480(minutes: object) -> None:
    tool, _ = day()
    with pytest.raises(ToolArgumentError):
        await tool.confirm_text({"minutes": minutes})
    with pytest.raises(ToolArgumentError):
        await tool.execute({"minutes": minutes}, "k")


def test_it_always_asks_first() -> None:
    tool, _ = day()
    assert tool.needs_confirmation({"minutes": 60})


async def test_a_failure_still_names_what_stays() -> None:
    tool, repo = make(task("a", "16:00"), task("b", "23:30"))
    repo.fails = {"a"}
    out = await tool.execute({"minutes": 60}, "k")
    assert out.endswith("falhou em Ta. Não mudei Tb: passaria da meia-noite.")


async def test_a_rerun_does_not_call_a_moved_task_unchanged() -> None:
    tool, repo = make(task("a", "22:30"))
    first = await tool.execute({"minutes": 60}, "k")
    assert await tool.execute({"minutes": 60}, "k") == first == "Empurrei 1 tarefa em 60 minutos."
    assert repo.starts() == {"a": "23:30"}
