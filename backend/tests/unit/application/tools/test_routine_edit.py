from __future__ import annotations

from datetime import date, datetime

import pytest

from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.application.tools.routine_edit import CheckinTask, CreateTask, EditTask
from app.domain.exceptions import RoutineSourceError, ToolArgumentError
from app.domain.routine import RoutineTask

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 4)


def clock() -> datetime:
    return datetime(2026, 12, 4, 20, 0)


def make() -> InMemoryRoutine:
    return InMemoryRoutine(
        [
            RoutineTask(TODAY, "19:00", 90, "Go inverte", "Go", "Planejada", "10 min", "", "a"),
            RoutineTask(TODAY, "18:00", 40, "Corrida C1", "Saúde", "Planejada", "", "", "b"),
            RoutineTask(TODAY, "20:00", 30, "Go revisão", "Go", "Planejada", "", "", "c"),
            RoutineTask(date(2026, 12, 5), "09:00", 60, "Inglês", "Inglês", "", "", "", "d"),
        ]
    )


async def test_checkin_by_title_defaults_to_today() -> None:
    repo = make()
    out = await CheckinTask(repo, repo, clock).execute({"task": "corrida", "status": "feita"}, "k")
    assert out == "Corrida C1 de hoje: Feita."
    assert repo.items["b"].status == "Feita"


async def test_checkin_by_kind_and_accentless_status() -> None:
    repo = make()
    out = await CheckinTask(repo, repo, clock).execute({"task": "saude", "status": "minima"}, "k")
    assert out == "Corrida C1 de hoje: Mínima."


async def test_checkin_on_another_day() -> None:
    repo = make()
    out = await CheckinTask(repo, repo, clock).execute(
        {"task": "inglês", "status": "Furou", "date": "2026-12-05"}, "k"
    )
    assert out == "Inglês de amanhã: Furou."


async def test_ambiguous_task_lists_the_options() -> None:
    repo = make()
    with pytest.raises(ToolArgumentError, match="19:00 Go inverte; 20:00 Go revisão"):
        await CheckinTask(repo, repo, clock).execute({"task": "go", "status": "Feita"}, "k")
    assert repo.items["a"].status == "Planejada"


async def test_exact_title_beats_a_looser_match() -> None:
    repo = make()
    await CheckinTask(repo, repo, clock).execute({"task": "Go inverte", "status": "Feita"}, "k")
    assert repo.items["a"].status == "Feita"


@pytest.mark.parametrize(
    "args", [{"task": "yoga", "status": "Feita"}, {"task": "corrida", "status": "talvez"}]
)
async def test_unknown_task_or_status_is_an_argument_error(args: dict[str, object]) -> None:
    repo = make()
    with pytest.raises(ToolArgumentError):
        await CheckinTask(repo, repo, clock).execute(args, "k")


async def test_edit_reschedules_and_rewrites() -> None:
    repo = make()
    out = await EditTask(repo, repo, clock).execute(
        {"task": "corrida", "new_date": "2026-12-05", "start": "7:00", "minimum": "caminhar"}, "k"
    )
    assert out == "Corrida C1 atualizada: dia amanhã, início 07:00, mínimo caminhar."
    task = repo.items["b"]
    assert (task.day, task.start, task.minimum, task.minutes) == (
        date(2026, 12, 5),
        "07:00",
        "caminhar",
        40,
    )


async def test_edit_needs_a_change_and_a_valid_time() -> None:
    repo = make()
    tool = EditTask(repo, repo, clock)
    with pytest.raises(ToolArgumentError, match="o que mudar"):
        await tool.execute({"task": "corrida"}, "k")
    with pytest.raises(ToolArgumentError, match="HH:MM"):
        await tool.execute({"task": "corrida", "start": "25:00"}, "k")


async def test_create_task() -> None:
    repo = make()
    out = await CreateTask(repo).execute(
        {"date": "2026-12-06", "title": "Leitura", "kind": "Inglês", "start": "8:30"}, "k"
    )
    assert out.startswith("Task criada: dom 06/12 08:30 Leitura")
    assert len(repo.items) == 5


async def test_in_memory_unknown_task_fails() -> None:
    with pytest.raises(RoutineSourceError):
        await make().set_status("zzz", "Feita")
