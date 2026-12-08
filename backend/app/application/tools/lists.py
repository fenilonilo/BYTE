from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import matches, object_schema, same, str_arg
from app.domain.exceptions import ToolArgumentError
from app.domain.lists import split_items
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.ports.lists import TaskListsPort

LIST = ("string", "Nome da lista, ex.: compras.")
ITEMS = ("string", "Itens separados por vírgula ou 'e'.")
MAX_BRIEFING_LISTS = 3


async def resolve_list(port: TaskListsPort, query: str) -> str:
    """An exact title wins over a loose match; no single match -> error naming the lists."""
    titles = await port.lists()
    hits = [t for t in titles if matches(query, t)]
    exact = [t for t in hits if same(t, query)]
    if len(exact) == 1 or len(hits) == 1:
        return (exact or hits)[0]
    raise ToolArgumentError("lista desconhecida ou ambígua; listas: " + ", ".join(titles))


def _wanted(args: Mapping[str, object]) -> tuple[str, ...]:
    wanted = split_items(str_arg(args, "items"))
    if not wanted:
        raise ToolArgumentError("argumento 'items' ausente ou inválido")
    return wanted


class ShowLists(Tool):
    spec = ToolSpec(
        name="show_lists",
        description="Lista os nomes das listas (compras, tarefas...).",
        parameters=object_schema({}),
        segment="lists",
    )

    def __init__(self, port: TaskListsPort) -> None:
        self._port = port

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return ", ".join(await self._port.lists()) or "nenhuma lista"


class ShowList(Tool):
    spec = ToolSpec(
        name="show_list",
        description="Mostra os itens em aberto de uma lista.",
        parameters=object_schema({"list": LIST}),
        segment="lists",
    )

    def __init__(self, port: TaskListsPort) -> None:
        self._port = port

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        title = await resolve_list(self._port, str_arg(args, "list"))
        return ", ".join(i.title for i in await self._port.items(title)) or "lista vazia"


class AddToList(Tool):
    spec = ToolSpec(
        name="add_to_list",
        description="Adiciona itens a uma lista (compras, tarefas). Pula os já na lista.",
        parameters=object_schema({"list": LIST, "items": ITEMS}),
        segment="lists",
    )

    def __init__(self, port: TaskListsPort) -> None:
        self._port = port

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        wanted = _wanted(args)
        title = await resolve_list(self._port, str_arg(args, "list"))
        known = [i.title for i in await self._port.items(title)]
        added: list[str] = []
        for item in wanted:
            if any(same(item, t) for t in [*known, *added]):
                continue
            await self._port.add(title, item)
            added.append(item)
        if not added:
            return f"{title}: nada novo"
        skipped = len(wanted) - len(added)
        return f"{title}: +{', '.join(added)}" + (f" ({skipped} já estava)" if skipped else "")


class CheckOff(Tool):
    spec = ToolSpec(
        name="check_off",
        description="Risca itens de uma lista (marca como feitos).",
        parameters=object_schema({"list": LIST, "items": ITEMS}),
        segment="lists",
    )

    def __init__(self, port: TaskListsPort) -> None:
        self._port = port

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        wanted = _wanted(args)
        title = await resolve_list(self._port, str_arg(args, "list"))
        open_items = list(await self._port.items(title))
        done: list[str] = []
        missing: list[str] = []
        for item in wanted:
            hit = next((i for i in open_items if same(i.title, item)), None) or next(
                (i for i in open_items if matches(item, i.title)), None
            )
            if hit is None:
                missing.append(item)
                continue
            await self._port.complete(title, hit.id)
            open_items.remove(hit)
            done.append(hit.title)
        parts = [f"{title}: riscado {', '.join(done)}"] if done else []
        if missing:
            parts.append(f"não achei: {', '.join(missing)}")
        return "; ".join(parts)


async def lists_briefing(port: TaskListsPort) -> str | None:
    """'Lista de compras: 4 itens.' for each non-empty list, at most three lists."""
    parts: list[str] = []
    for title in await port.lists():
        count = len(await port.items(title))
        if count:
            parts.append(f"Lista de {title}: {count} {'item' if count == 1 else 'itens'}.")
        if len(parts) == MAX_BRIEFING_LISTS:
            break
    return " ".join(parts) or None
