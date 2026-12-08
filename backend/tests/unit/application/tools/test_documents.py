from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_documents import InMemoryDocuments
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.tools.catalog import build_tool_registry
from app.application.tools.documents import CreateDocument
from app.application.week_data import WeekData
from app.domain.documents import MAX_ACTIVE, DocumentJob, DocumentStatus
from app.domain.exceptions import ToolArgumentError

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _week(clock: Clock) -> WeekData:
    return WeekData(None, InMemoryExpenses(), InMemoryCalendar(), clock)


def _tool() -> tuple[CreateDocument, InMemoryDocuments, Clock]:
    store, clock = InMemoryDocuments(), Clock()
    return CreateDocument(store, _week(clock), clock), store, clock


async def test_queues_a_job() -> None:
    tool, store, _ = _tool()
    out = await tool.execute({"title": "Relatório", "request": "Faça um relatório"}, "k")
    assert out == "Pedido enviado; aviso quando ficar pronto."
    docs = await store.all()
    assert [d.status for d in docs] == [DocumentStatus.QUEUED]


async def test_same_key_later_queues_two_jobs() -> None:
    tool, store, clock = _tool()
    args = {"title": "T", "request": "R"}
    await tool.execute(args, "call-0")
    clock.now += timedelta(seconds=1)
    await tool.execute(args, "call-0")
    assert len(await store.all()) == 2


async def test_attach_semana_uses_week_data() -> None:
    store, clock = InMemoryDocuments(), Clock()
    week = _week(clock)
    seen: list[str] = []

    class Spy(InMemoryDocuments):
        async def submit(self, job: DocumentJob) -> None:
            seen.append(job.attachment)
            await super().submit(job)

    tool = CreateDocument(Spy(), week, clock)
    await tool.execute({"title": "T", "request": "R", "attach": "semana"}, "k")
    await tool.execute({"title": "T", "request": "R"}, "k2")
    assert seen == [await week.compose(), ""]
    assert not await store.all()


@pytest.mark.parametrize(
    "args",
    [
        {"title": "x" * 81, "request": "R"},
        {"title": "T", "request": "x" * 4001},
        {"title": "T", "request": "R", "attach": "outra"},
    ],
)
async def test_bad_args(args: dict[str, object]) -> None:
    tool, store, _ = _tool()
    with pytest.raises(ToolArgumentError):
        await tool.execute(args, "k")
    assert not await store.all()


async def test_active_limit() -> None:
    tool, store, clock = _tool()
    for i in range(MAX_ACTIVE):
        await tool.execute({"title": "T", "request": "R"}, f"k{i}")
        clock.now += timedelta(seconds=1)
    out = await tool.execute({"title": "T", "request": "R"}, "k9")
    assert out == "já há 5 documentos em andamento; espere um terminar"
    assert len(await store.all()) == MAX_ACTIVE


async def test_finished_jobs_do_not_count() -> None:
    tool, store, clock = _tool()
    for i in range(MAX_ACTIVE):
        await tool.execute({"title": "T", "request": "R"}, f"k{i}")
        clock.now += timedelta(seconds=1)
    for doc in await store.all():
        store.set_status(doc.id, DocumentStatus.READY)
    assert (await tool.execute({"title": "T", "request": "R"}, "k9")).startswith("Pedido")


def _registry(documents: object) -> list[str]:
    reg = build_tool_registry(
        InMemoryLight(),
        InMemoryClimate(),
        InMemoryMusic(),
        InMemoryCalendar(),
        InMemoryExpenses(),
        documents=documents,  # type: ignore[arg-type]
    )
    return [t.spec.name for t in reg.values()]


def test_registry_gate() -> None:
    clock = Clock()
    assert "create_document" not in _registry(None)
    assert "create_document" in _registry((InMemoryDocuments(), _week(clock), clock))
