from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.unavailable import UnavailableHolidays, UnavailableWeather
from app.api import deps
from app.domain.parcels import ParcelStatus as S, Sighting
from tests.fakes.world import TOKEN

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    monkeypatch.setenv("BYTE_REMINDERS_PATH", str(tmp_path / "reminders.json"))
    monkeypatch.setenv("BYTE_DIARY_DIR", str(tmp_path / "diary"))
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(deps, "get_weather", UnavailableWeather)
    monkeypatch.setattr(deps, "get_holiday_port", UnavailableHolidays)


async def test_the_tools_briefing_and_anything_see_the_same_list() -> None:
    now = datetime.now().astimezone()
    await deps.get_parcels().record(
        [Sighting("gmail", S.SAIU_PARA_ENTREGA, now, code="AB123456789BR", product="Fone")]
    )
    registry = deps.get_tools()
    assert '"Fone"' in await registry.get("list_parcels").execute({}, "k")
    assert registry.get("track_parcel").spec.segment == "lists"
    line = 'Encomendas de hoje: "Fone", saiu para entrega.'
    assert line in await deps.get_briefing().compose()
    assert line in await deps.get_anything().compose()


async def test_without_a_key_there_is_no_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PACOTEVICIO_KEY", "")
    monkeypatch.setattr(deps.get_settings(), "pacotevicio_key", None)
    assert deps.get_parcel_sources() == ()
    assert deps.get_parcels().attribution is None
    checks = (await deps.get_diagnostics().run()).checks
    assert next(c for c in checks if c.key == "parcels.tracker").status == "off"


async def test_with_a_key_the_tracker_is_the_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PACOTEVICIO_KEY", "pv_test")
    service = deps.get_parcels()
    assert [s.name for s in service.sources()] == ["pacotevicio"]
    assert service.attribution is not None
    checks = (await deps.get_diagnostics().run()).checks
    row = next(c for c in checks if c.key == "parcels.tracker")
    assert (row.status, row.reason) == ("ok", "0 consultas em 30 dias")
