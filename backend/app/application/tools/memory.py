from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import matches, object_schema, same, str_arg
from app.domain.exceptions import MemoryNotFoundError, ToolArgumentError
from app.domain.memory import MAX_FACT_CHARS, MemoryFact, looks_secret
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.ports.memory import MemoryStorePort


class Remember(Tool):
    spec = ToolSpec(
        name="remember",
        description=(
            "Guarda um fato durável sobre o dono (preferência, pessoa, rotina), "
            "em terceira pessoa, curto."
        ),
        parameters=object_schema({"text": ("string", "O fato, até 200 caracteres.")}),
        segment="agenda",
    )

    def __init__(self, store: MemoryStorePort, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        text = str_arg(args, "text")
        if len(text) > MAX_FACT_CHARS:
            raise ToolArgumentError(f"fato longo demais (máximo {MAX_FACT_CHARS} caracteres)")
        if looks_secret(text):
            return "não guardo senhas nem números de cartão"
        # strict equality: a fact that extends an old one is new, not a duplicate
        if any(same(text, f.text) for f in await self._store.all()):
            return "guardado"
        fact_id = hashlib.sha256(key.encode()).hexdigest()[:6]
        await self._store.put(MemoryFact(fact_id, text, self._clock()))
        return "guardado"


class Forget(Tool):
    spec = ToolSpec(
        name="forget",
        description="Esquece um fato guardado sobre o dono, pelo assunto.",
        parameters=object_schema({"text": ("string", "Trecho do fato a esquecer.")}),
        segment="agenda",
    )

    def __init__(self, store: MemoryStorePort) -> None:
        self._store = store

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        query = str_arg(args, "text")
        found = [f for f in await self._store.all() if matches(query, f.text)]
        if not found:
            raise MemoryNotFoundError("nenhum fato com esse assunto")
        if len(found) > 1:
            raise ToolArgumentError(f"mais de um fato: {'; '.join(f.text for f in found)}")
        await self._store.remove(found[0].id)
        return f"esquecido: {found[0].text}"


class ListMemories(Tool):
    spec = ToolSpec(
        name="list_memories",
        description="Lista tudo o que você sabe sobre o dono.",
        parameters=object_schema({}),
        segment="agenda",
    )

    def __init__(self, store: MemoryStorePort) -> None:
        self._store = store

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return "; ".join(f.text for f in await self._store.all()) or "nada guardado"
