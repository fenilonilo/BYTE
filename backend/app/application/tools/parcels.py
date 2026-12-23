from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.tool import Tool
from app.application.tools.args import object_schema, opt_str, str_arg
from app.domain.parcels import MANUAL, MAX_SPOKEN, name, status_words
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.application.parcels import ParcelService


class TrackParcel(Tool):
    spec = ToolSpec(
        name="track_parcel",
        description="Põe na lista de encomendas um código de rastreio ou link https.",
        parameters=object_schema(
            {
                "value": ("string", "Código ou link, sem mais nada."),
                "label": ("string", "Nome que ele deu."),
            },
            required=["value"],
        ),
        segment="lists",
    )

    def __init__(self, parcels: ParcelService) -> None:
        self._parcels = parcels

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        parcel = await self._parcels.track(str_arg(args, "value"), opt_str(args, "label") or "")
        named = name(parcel)
        said = f"Anotei {named}." if named.startswith('"') else f"Anotei a {named}."
        if not parcel.code:
            if not self._parcels.watches_links:
                return f"{said} Não consigo acompanhar link agora, só guardo na lista."
            if parcel.note:
                return f"Anotei, mas {parcel.note}; só guardo na lista."
        elif not self._parcels.followed:
            return f"{said} Sem rastreador configurado, só guardo na lista."
        if parcel.sources - {MANUAL}:
            return f"{said} Aviso quando mudar."
        what = "o rastreio" if parcel.code else "a página"
        return f"{said} Consulto {what} em até meia hora e aviso quando mudar."


class ListParcels(Tool):
    spec = ToolSpec(
        name="list_parcels",
        description="Diz como estão as encomendas dele.",
        parameters=object_schema({}),
        segment="lists",
    )

    def __init__(self, parcels: ParcelService) -> None:
        self._parcels = parcels

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        listed = await self._parcels.visible()
        if not listed:
            return "Nenhuma encomenda na lista."
        said = "; ".join(f"{name(p)}: {status_words(p)}" for p in listed[:MAX_SPOKEN])
        rest = len(listed) - MAX_SPOKEN
        return f"{said}." + (f" E mais {rest}." if rest > 0 else "")
