from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_parcels import InMemoryParcelStore
from app.application.parcels import ParcelService
from app.application.tools.parcels import ListParcels, TrackParcel
from app.domain.exceptions import ToolArgumentError
from app.domain.parcels import Parcel, ParcelStatus as S, Sighting
from app.ports.parcels import ParcelLinkPort, ParcelSourcePort
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
CODE = "AB123456789BR"


class Silent(ParcelSourcePort):
    name = "silent"

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        return ()


class Pages(ParcelLinkPort):
    name = "link"
    note = ""

    async def fetch(self, parcels: Sequence[Parcel], now: datetime) -> Sequence[Sighting]:
        return ()

    async def probe(self, url: str) -> str:
        return self.note


@pytest.fixture
def service(tmp_path: Path) -> ParcelService:
    reminders = JsonReminderStore(tmp_path / "r.json")
    return ParcelService(InMemoryParcelStore(), (), reminders, lambda: NOW, RecordingLogger())


async def test_track_says_what_it_can_do_and_never_the_code(service: ParcelService) -> None:
    said = await TrackParcel(service).execute({"value": CODE, "label": "Fone"}, "k")
    assert said == 'Anotei "Fone". Sem rastreador configurado, só guardo na lista.'
    assert (await service.visible())[0].code == CODE
    with pytest.raises(ToolArgumentError):
        await TrackParcel(service).execute({"value": "cadê"}, "k")
    with pytest.raises(ToolArgumentError):
        await TrackParcel(service).execute({}, "k")


async def test_track_without_a_name(service: ParcelService) -> None:
    said = await TrackParcel(service).execute({"value": CODE}, "k")
    assert said.startswith("Anotei a encomenda. ")


async def test_track_with_a_tracker_says_when_it_will_look(tmp_path: Path) -> None:
    service = ParcelService(
        InMemoryParcelStore(),
        (Silent(),),
        JsonReminderStore(tmp_path / "r.json"),
        lambda: NOW,
        RecordingLogger(),
    )
    said = await TrackParcel(service).execute({"value": CODE}, "k")
    assert said == "Anotei a encomenda. Consulto o rastreio em até meia hora e aviso quando mudar."
    await service.record([Sighting("silent", S.ENVIADO, NOW, code=CODE)])
    again = await TrackParcel(service).execute({"value": CODE}, "k")
    assert again == "Anotei a encomenda. Aviso quando mudar."
    link = await TrackParcel(service).execute({"value": "https://x.test/1"}, "k")
    assert link == "Anotei a encomenda. Não consigo acompanhar link agora, só guardo na lista."


async def test_track_a_link_with_and_without_a_readable_page(tmp_path: Path) -> None:
    pages = Pages()
    reminders = JsonReminderStore(tmp_path / "r.json")
    service = ParcelService(
        InMemoryParcelStore(), (pages,), reminders, lambda: NOW, RecordingLogger()
    )
    tool = TrackParcel(service)
    said = await tool.execute({"value": "https://x.test/1"}, "k")
    assert said == "Anotei a encomenda. Consulto a página em até meia hora e aviso quando mudar."
    await service.record([Sighting("link", S.ENVIADO, NOW, url="https://x.test/1")])
    again = await tool.execute({"value": "https://x.test/1"}, "k")
    assert again == "Anotei a encomenda. Aviso quando mudar."
    pages.note = "não consigo ler essa página"
    said = await tool.execute({"value": "https://x.test/2"}, "k")
    assert said == "Anotei, mas não consigo ler essa página; só guardo na lista."
    code = await tool.execute({"value": CODE}, "k")
    assert code == "Anotei a encomenda. Sem rastreador configurado, só guardo na lista."


async def test_list_nothing(service: ParcelService) -> None:
    assert await ListParcels(service).execute({}, "k") == "Nenhuma encomenda na lista."


async def test_list_speaks_five_closest_and_counts_the_rest(service: ParcelService) -> None:
    await service.record(
        [
            Sighting("gmail", S.PEDIDO, NOW, code=f"AB{i:09d}BR", product=f"Item {i}")
            for i in range(6)
        ]
        + [
            Sighting(
                "gmail",
                S.SAIU_PARA_ENTREGA,
                NOW,
                store="amazon",
                order="701-1",
                eta=date(2026, 12, 24),
                url="https://x.test/segredo",
            )
        ]
    )
    said = await ListParcels(service).execute({}, "k")
    assert said.startswith(
        "encomenda da Amazon: saiu para entrega, previsto para 24 de dezembro; "
        '"Item 0": pedido feito;'
    )
    assert said.endswith('"Item 3": pedido feito. E mais 2.')
    assert not any(secret in said for secret in ("AB0", "701-1", "http"))


def test_descriptions_are_one_sentence(service: ParcelService) -> None:
    for tool in (TrackParcel(service), ListParcels(service)):
        assert tool.spec.segment == "lists"
        assert tool.spec.description.count(".") == 1
