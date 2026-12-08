from __future__ import annotations

import pytest

from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_memory_store import InMemoryMemoryStore
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.application.tools.catalog import build_tool_registry
from app.application.tools.memory import Forget, ListMemories, Remember
from app.domain.exceptions import MemoryNotFoundError, ToolArgumentError
from tests.fakes.clock import wall


@pytest.mark.unit
async def test_remember_stores_a_fact() -> None:
    store = InMemoryMemoryStore()
    assert await Remember(store, wall).execute({"text": "prefere o ar em 23"}, "k1") == "guardado"
    (saved,) = await store.all()
    assert (saved.text, saved.created_at) == ("prefere o ar em 23", wall())


@pytest.mark.unit
async def test_remember_does_not_store_the_same_fact_twice() -> None:
    store = InMemoryMemoryStore()
    remember = Remember(store, wall)
    await remember.execute({"text": "Prefere o ar em 23"}, "k1")
    assert await remember.execute({"text": "prefere o ar em 23"}, "k2") == "guardado"
    assert len(await store.all()) == 1


@pytest.mark.unit
async def test_remember_keeps_a_fact_that_extends_an_old_one() -> None:
    store = InMemoryMemoryStore()
    remember = Remember(store, wall)
    await remember.execute({"text": "academia segunda"}, "k1")
    await remember.execute({"text": "academia segunda e quarta"}, "k2")
    assert len(await store.all()) == 2


@pytest.mark.unit
@pytest.mark.parametrize("text", ["a senha do wifi é abc", "cartão 4111 1111 1111 1111"])
async def test_remember_refuses_secrets(text: str) -> None:
    store = InMemoryMemoryStore()
    out = await Remember(store, wall).execute({"text": text}, "k1")
    assert out == "não guardo senhas nem números de cartão"
    assert await store.all() == ()


@pytest.mark.unit
@pytest.mark.parametrize("args", [{"text": "x" * 201}, {"text": " "}, {}])
async def test_remember_rejects_bad_arguments(args: dict[str, object]) -> None:
    with pytest.raises(ToolArgumentError):
        await Remember(InMemoryMemoryStore(), wall).execute(args, "k1")


@pytest.mark.unit
async def test_forget_removes_the_matching_fact_ignoring_accents() -> None:
    store = InMemoryMemoryStore()
    await Remember(store, wall).execute({"text": "Minha mãe se chama Ana"}, "k1")
    assert await Forget(store).execute({"text": "mae"}, "k") == "esquecido: Minha mãe se chama Ana"
    assert await store.all() == ()


@pytest.mark.unit
async def test_forget_unknown_and_ambiguous() -> None:
    store = InMemoryMemoryStore()
    remember = Remember(store, wall)
    await remember.execute({"text": "ar em 23"}, "k1")
    await remember.execute({"text": "ar da sala fica ligado"}, "k2")
    with pytest.raises(MemoryNotFoundError):
        await Forget(store).execute({"text": "academia"}, "k")
    with pytest.raises(ToolArgumentError, match="ar em 23; ar da sala"):
        await Forget(store).execute({"text": "ar"}, "k")


@pytest.mark.unit
async def test_list_memories() -> None:
    store = InMemoryMemoryStore()
    assert await ListMemories(store).execute({}, "k") == "nada guardado"
    await Remember(store, wall).execute({"text": "academia é segunda"}, "k1")
    assert await ListMemories(store).execute({}, "k") == "academia é segunda"


@pytest.mark.unit
def test_catalog_registers_memory_tools_in_agenda() -> None:
    registry = build_tool_registry(
        InMemoryLight(),
        InMemoryClimate(),
        InMemoryMusic(),
        InMemoryCalendar(),
        InMemoryExpenses(),
        memory=(InMemoryMemoryStore(), wall),
    )
    names = {"remember", "forget", "list_memories"}
    assert {t.spec.segment for t in registry.values() if t.spec.name in names} == {"agenda"}
    assert names <= {t.spec.name for t in registry.values()}
