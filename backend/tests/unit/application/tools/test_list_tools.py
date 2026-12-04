from __future__ import annotations

import pytest

from app.adapters.memory.in_memory_lists import InMemoryLists
from app.application.tools.lists import AddToList, CheckOff, ShowList, ShowLists, lists_briefing
from app.domain.exceptions import ToolArgumentError
from app.domain.lists import split_items


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("leite", ("leite",)),
        ("leite, café e pão", ("leite", "café", "pão")),
        ("leite e café", ("leite", "café")),
        (" arroz ,, feijão ", ("arroz", "feijão")),
        ("pé de moleque", ("pé de moleque",)),  # "e" inside a word never splits
        ("", ()),
    ],
)
def test_split_items(text: str, expected: tuple[str, ...]) -> None:
    assert split_items(text) == expected


@pytest.mark.unit
async def test_add_show_and_dedupe() -> None:
    port = InMemoryLists()
    add, show = AddToList(port), ShowList(port)
    assert await show.execute({"list": "compras"}, "k") == "lista vazia"
    out = await add.execute({"list": "Compras", "items": "leite, café e leite"}, "k")
    assert out == "compras: +leite, café (1 já estava)"
    assert await add.execute({"list": "compras", "items": "LEITE e pão"}, "k") == (
        "compras: +pão (1 já estava)"
    )
    assert await add.execute({"list": "compras", "items": "leite"}, "k") == "compras: nada novo"
    assert await show.execute({"list": "compras"}, "k") == "leite, café, pão"


@pytest.mark.unit
async def test_check_off_reports_what_was_not_found() -> None:
    port = InMemoryLists()
    await AddToList(port).execute({"list": "compras", "items": "leite, café, pão"}, "k")
    out = await CheckOff(port).execute({"list": "compras", "items": "leite e arroz"}, "k")
    assert out == "compras: riscado leite; não achei: arroz"
    assert await ShowList(port).execute({"list": "compras"}, "k") == "café, pão"


@pytest.mark.unit
async def test_check_off_matches_loosely() -> None:
    port = InMemoryLists()
    await AddToList(port).execute({"list": "compras", "items": "leite integral"}, "k")
    out = await CheckOff(port).execute({"list": "compras", "items": "leite"}, "k")
    assert out == "compras: riscado leite integral"


@pytest.mark.unit
async def test_unknown_list_names_the_existing_ones() -> None:
    with pytest.raises(ToolArgumentError, match="compras, tarefas"):
        await ShowList(InMemoryLists()).execute({"list": "cofre"}, "k")


@pytest.mark.unit
async def test_empty_items_are_refused() -> None:
    with pytest.raises(ToolArgumentError):
        await AddToList(InMemoryLists()).execute({"list": "compras", "items": " , "}, "k")


@pytest.mark.unit
async def test_show_lists() -> None:
    assert await ShowLists(InMemoryLists()).execute({}, "k") == "compras, tarefas"


@pytest.mark.unit
async def test_briefing_text_skips_empty_lists_and_caps_at_three() -> None:
    port = InMemoryLists(("a", "b", "c", "d"))
    assert await lists_briefing(port) is None
    for title in ("a", "b", "c", "d"):
        await port.add(title, "x")
    await port.add("a", "y")
    assert (
        await lists_briefing(port) == "Lista de a: 2 itens. Lista de b: 1 item. Lista de c: 1 item."
    )
