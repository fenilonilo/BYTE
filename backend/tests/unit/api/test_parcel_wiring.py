from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import SecretStr

from app.adapters.memory.unavailable import UnavailableHolidays, UnavailableWeather
from app.api import deps
from app.domain.model import ModelMessage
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


async def test_without_a_key_or_a_model_there_is_no_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PACOTEVICIO_KEY", "")
    monkeypatch.setattr(deps.get_settings(), "pacotevicio_key", None)
    monkeypatch.setattr(deps.get_settings(), "openai_api_key", None)
    monkeypatch.setattr(deps.get_settings(), "chat_provider", "openai")
    assert deps.get_parcel_sources() == ()
    assert deps.get_parcels().attribution is None
    checks = (await deps.get_diagnostics().run()).checks
    for key in ("parcels.tracker", "parcels.links"):
        assert next(c for c in checks if c.key == key).status == "off"


async def test_with_a_key_the_tracker_is_the_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PACOTEVICIO_KEY", "pv_test")
    service = deps.get_parcels()
    assert [s.name for s in service.sources()] == ["pacotevicio", "link"]
    assert service.attribution is not None
    checks = (await deps.get_diagnostics().run()).checks
    row = next(c for c in checks if c.key == "parcels.tracker")
    assert (row.status, row.reason) == ("ok", "0 consultas em 30 dias")


async def test_with_a_model_links_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps.get_settings(), "pacotevicio_key", None)
    assert [s.name for s in deps.get_parcels().sources()] == ["link"]
    checks = (await deps.get_diagnostics().run()).checks
    row = next(c for c in checks if c.key == "parcels.links")
    assert (row.status, row.reason) == ("ok", "todos os links são lidos")


async def test_the_page_reader_has_no_web_search(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []

    async def generate(**request: Any) -> object:
        sent.append(request["config"])
        return SimpleNamespace(candidates=[SimpleNamespace(content=None)])

    client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate)))
    monkeypatch.setattr(deps, "get_gemini", lambda: client)
    monkeypatch.setattr(deps.get_settings(), "chat_provider", "gemini")
    monkeypatch.setattr(deps.get_settings(), "gemini_api_key", SecretStr("g-test"))
    source = deps.get_link_source()
    assert source is not None
    await source.model.complete([ModelMessage("user", "pagina")], ())
    (config,) = sent
    assert not config.tools
    assert config.tool_config is None


async def test_with_a_gmail_token_mail_is_a_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps.get_settings(), "google_client_id", "cid")
    monkeypatch.setattr(deps.get_settings(), "google_client_secret", SecretStr("cs"))
    monkeypatch.setattr(deps.get_settings(), "gmail_refresh_token", SecretStr("rt"))
    monkeypatch.setattr(deps.get_settings(), "pacotevicio_key", None)
    service = deps.get_parcels()
    assert [s.name for s in service.sources()] == ["gmail", "link"]
    assert not service.followed
    checks = (await deps.get_diagnostics().run()).checks
    row = next(c for c in checks if c.key == "parcels.gmail")
    assert (row.status, row.reason) == ("ok", "ainda não li")


async def test_without_a_gmail_token_the_row_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps.get_settings(), "gmail_refresh_token", None)
    assert deps.get_gmail_orders() is None
    checks = (await deps.get_diagnostics().run()).checks
    assert next(c for c in checks if c.key == "parcels.gmail").status == "off"


async def test_calendar_set_up_but_no_mail_login_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps.get_settings(), "google_client_id", "cid")
    monkeypatch.setattr(deps.get_settings(), "google_client_secret", SecretStr("cs"))
    monkeypatch.setattr(deps.get_settings(), "gmail_refresh_token", None)
    checks = (await deps.get_diagnostics().run()).checks
    assert next(c for c in checks if c.key == "parcels.gmail").status == "off"


async def test_the_phone_row_is_off_until_a_first_notice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(deps.get_settings(), "state_dir", str(tmp_path / "state"))
    row = next(c for c in (await deps.get_diagnostics().run()).checks if c.key == "parcels.phone")
    assert row.status == "off"
    now = datetime.now().astimezone()
    await deps.get_phone_notices().take("amazon", "Promoção", "", now)
    deps.get_diagnostics.cache_clear()
    row = next(c for c in (await deps.get_diagnostics().run()).checks if c.key == "parcels.phone")
    assert row.status == "ok"
    assert row.reason.endswith("1 não reconhecidos")
    assert row.hint == "app: ligar Repassar avisos de lojas; docs/jarvis/FEATURES.md"
