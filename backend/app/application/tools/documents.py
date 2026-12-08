from __future__ import annotations

from typing import TYPE_CHECKING, cast

from app.application.tool import Tool
from app.application.tools.args import object_schema, str_arg
from app.domain.documents import (
    MAX_ACTIVE,
    MAX_REQUEST,
    MAX_TITLE,
    DocumentJob,
    DocumentStatus,
    document_id,
)
from app.domain.exceptions import ToolArgumentError
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.application.week_data import WeekData
    from app.ports.document_store import DocumentStorePort

ACTIVE = (DocumentStatus.QUEUED, DocumentStatus.WORKING)


def _schema() -> dict[str, object]:
    schema = object_schema(
        {
            "title": ("string", "Título curto do documento"),
            "request": ("string", "O que o documento deve conter"),
            "attach": ("string", "'semana' anexa os dados reais da semana"),
        },
        required=["title", "request"],
    )
    schema["properties"] = {
        **cast("dict[str, dict[str, object]]", schema["properties"]),
        "attach": {
            "type": "string",
            "description": "'semana' anexa os dados reais da semana",
            "enum": ["semana"],
        },
    }
    return schema


class CreateDocument(Tool):
    spec = ToolSpec(
        name="create_document",
        description=(
            "Pede ao Claude no servidor um documento (relatório, pesquisa, texto, PDF). Demora; "
            "o Byte avisa quando ficar pronto. attach='semana' anexa os dados reais da semana."
        ),
        parameters=_schema(),
        segment="projects",
    )

    def __init__(
        self, store: DocumentStorePort, week: WeekData | None, clock: Callable[[], datetime]
    ) -> None:
        self._store = store
        self._week = week
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        title, request = str_arg(args, "title"), str_arg(args, "request")
        if len(title) > MAX_TITLE or len(request) > MAX_REQUEST:
            raise ToolArgumentError("título ou pedido longo demais")
        attach = args.get("attach")
        if attach not in (None, "", "semana"):
            raise ToolArgumentError("argumento 'attach' deve ser: semana")
        if attach == "semana" and self._week is None:
            raise ToolArgumentError("dados da semana indisponíveis")
        active = [d for d in await self._store.all() if d.status in ACTIVE]
        if len(active) >= MAX_ACTIVE:
            return f"já há {MAX_ACTIVE} documentos em andamento; espere um terminar"
        attachment = await self._week.compose() if attach == "semana" and self._week else ""
        now = self._clock()
        await self._store.submit(
            DocumentJob(document_id(key, now), title, request, attachment, now)
        )
        return "Pedido enviado; aviso quando ficar pronto."
