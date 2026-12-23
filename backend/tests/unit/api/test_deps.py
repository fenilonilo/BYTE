from __future__ import annotations

import sys
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.cached_speech import CachedSpeech
from app.adapters.finflow.finflow_finance import FinFlowFinance
from app.adapters.gemini.chat_model import GeminiChatModel
from app.adapters.gemini.live_session import GeminiLiveSessionAdapter
from app.adapters.memory.in_memory_climate import InMemoryClimate
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_knowledge import InMemoryKnowledge
from app.adapters.memory.in_memory_light import InMemoryLight
from app.adapters.memory.in_memory_music import InMemoryMusic
from app.adapters.memory.unavailable import (
    UnavailableChatModel,
    UnavailableLive,
    UnavailableWeather,
)
from app.adapters.openai.live_session import OpenAILiveSessionAdapter
from app.adapters.spotify.spotify_music import SpotifyMusic
from app.adapters.thinq.thinq_climate import ThinQClimate
from app.adapters.tuya.tuya_light import TuyaLight
from app.api import deps
from app.domain.finance import Bill

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

LAMP = '{"lampada": {"device_id": "d", "address": "192.168.0.5", "local_key": "k", "version": 3.3}}'
DEVICE_VARIABLES = (
    "BYTE_TUYA_LIGHTS",
    "BYTE_THINQ_ACCESS_SECRET",
    "BYTE_SPOTIFY_CLIENT_ID",
    "BYTE_SPOTIFY_REFRESH_TOKEN",
    "BYTE_PROJECTS",
    "BYTE_CAMERAS",
    "BYTE_GO2RTC_URL",
    "BYTE_DATABASE_URL",
)


@pytest.fixture(autouse=True)
def base_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A valid core config, no .env in the working directory and no device configured."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BYTE_API_TOKEN", "k" * 32)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    for name in DEVICE_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.unit
def test_unconfigured_devices_run_against_the_in_memory_adapters() -> None:
    assert isinstance(deps.get_light(), InMemoryLight)
    assert isinstance(deps.get_climate(), InMemoryClimate)
    assert isinstance(deps.get_music(), InMemoryMusic)


@pytest.mark.unit
def test_configured_lamps_select_the_tuya_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_TUYA_LIGHTS", LAMP)
    assert isinstance(deps.get_light(), TuyaLight)


@pytest.mark.unit
def test_a_thinq_token_selects_the_thinq_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_THINQ_ACCESS_SECRET", "token")
    assert isinstance(deps.get_climate(), ThinQClimate)


@pytest.mark.unit
def test_spotify_needs_both_the_client_id_and_the_refresh_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_SPOTIFY_CLIENT_ID", "client")
    assert isinstance(deps.get_music(), InMemoryMusic)
    deps.get_settings.cache_clear()
    deps.get_music.cache_clear()
    monkeypatch.setenv("BYTE_SPOTIFY_REFRESH_TOKEN", "refresh")
    assert isinstance(deps.get_music(), SpotifyMusic)


@pytest.mark.unit
def test_the_tool_registry_uses_whatever_adapters_were_selected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_TUYA_LIGHTS", LAMP)
    names = {t.spec.name for t in deps.get_tools().values()}
    assert {"set_light", "set_climate", "play_music", "delete_event", "add_expense"} <= names


@pytest.mark.unit
def test_money_goes_through_finflow_only_when_url_and_token_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_FINFLOW_MCP_URL", "http://mcp:8001/mcp")
    assert isinstance(deps.get_expenses(), InMemoryExpenses)
    deps.get_settings.cache_clear()
    deps.get_expenses.cache_clear()
    monkeypatch.setenv("BYTE_FINFLOW_MCP_TOKEN", "f" * 32)
    assert isinstance(deps.get_expenses(), FinFlowFinance)


@pytest.mark.unit
def test_a_missing_mcp_extra_falls_back_to_memory_instead_of_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_FINFLOW_MCP_URL", "http://mcp:8001/mcp")
    monkeypatch.setenv("BYTE_FINFLOW_MCP_TOKEN", "f" * 32)
    monkeypatch.setitem(sys.modules, "app.adapters.finflow.client", None)
    assert isinstance(deps.get_expenses(), InMemoryExpenses)


@pytest.mark.unit
async def test_the_briefing_names_bills_due_in_the_next_three_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(deps, "get_weather", UnavailableWeather)
    today = deps.get_wall_clock()().date()
    ledger = deps.get_expenses()
    assert isinstance(ledger, InMemoryExpenses)
    ledger.add_bill(Bill("1", "Unimed", 38000, today + timedelta(days=2)))
    ledger.add_bill(Bill("2", "Longe", 100, today + timedelta(days=9)))
    text = await deps.get_briefing().compose()
    assert "Contas a vencer: Unimed, 380 reais" in text
    assert "Longe" not in text


@pytest.mark.unit
def test_live_provider_picks_the_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(deps.get_live_port(), OpenAILiveSessionAdapter)
    deps.get_settings.cache_clear()
    deps.get_live_port.cache_clear()
    monkeypatch.setenv("BYTE_LIVE_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_GEMINI_API_KEY", "g-test")
    assert isinstance(deps.get_live_port(), GeminiLiveSessionAdapter)


@pytest.mark.unit
def test_chat_provider_picks_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    deps.get_settings.cache_clear()
    monkeypatch.setenv("BYTE_CHAT_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_LIVE_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_GEMINI_API_KEY", "g-test")
    monkeypatch.delenv("BYTE_OPENAI_API_KEY")
    assert isinstance(deps.get_chat_model(), GeminiChatModel)


PROJECTS = '{"Byte": {"path": "D:/P/Byte"}}'


def which(found: str | None) -> Callable[[str], str | None]:
    return lambda _name: found


@pytest.mark.unit
def test_no_projects_means_no_project_tools_session_or_indexer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(deps, "routine_indexed", lambda: False)
    assert deps.get_project_session() is None
    assert deps.get_indexer() is None
    assert "search_projects" not in {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_the_routine_is_indexed_and_searchable_without_projects() -> None:
    indexer = deps.get_indexer()
    assert indexer is not None
    routine = [(p.name, p.docs) for p in indexer._projects]  # pyright: ignore[reportPrivateUsage]
    assert routine == [("rotina", ("rotina.md", "rotina-notion.md"))]
    names = {t.spec.name for t in deps.get_tools().values()}
    assert "search_routine" in names
    assert "search_projects" not in names


@pytest.mark.unit
def test_no_embedder_means_no_routine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps, "get_embedder", lambda: None)
    assert deps.routine_indexed() is False
    assert "search_routine" not in {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_knowledge_memory_without_database_url() -> None:
    assert isinstance(deps.get_knowledge(), InMemoryKnowledge)


@pytest.mark.unit
def test_projects_register_search_and_terminal_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PROJECTS", PROJECTS)
    monkeypatch.setattr(deps.shutil, "which", which("C:/bin/claude.exe"))
    names = {t.spec.name for t in deps.get_tools().values()}
    assert "search_projects" in names
    if sys.platform == "win32":
        assert {"open_project", "close_project"} <= names
    assert deps.get_project_names() == ("Byte",)


@pytest.mark.unit
def test_session_none_without_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PROJECTS", PROJECTS)
    monkeypatch.setattr(deps.shutil, "which", which(None))
    assert deps.get_project_session() is None
    assert "open_project" not in {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_a_missing_piper_voice_falls_back_to_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    # reminders still fire as a beep; the boot must not die on a voice file left behind
    from app.adapters.memory.silent_speech import SilentSpeech  # noqa: PLC0415 - lazy import in test

    monkeypatch.setenv("BYTE_PIPER_MODEL", "models/missing.onnx")
    deps.get_settings.cache_clear()
    deps.get_speech.cache_clear()
    assert isinstance(deps.get_speech(), SilentSpeech)


@pytest.mark.unit
def test_notion_sync_needs_the_token_and_both_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    assert deps.get_routine_sync() is None
    monkeypatch.setenv("BYTE_NOTION_TOKEN", "secret_x")
    monkeypatch.setenv("BYTE_NOTION_ROUTINE_PAGE", "page")
    deps.get_settings.cache_clear()
    deps.get_routine_sync.cache_clear()
    deps.get_notion.cache_clear()
    assert deps.get_routine_sync() is None  # no Tasks database yet
    monkeypatch.setenv("BYTE_NOTION_TASKS_DB", "db")
    deps.get_settings.cache_clear()
    deps.get_routine_sync.cache_clear()
    deps.get_notion.cache_clear()
    assert deps.get_routine_sync() is not None
    assert "routine_tasks" in {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_notion_copy_is_written_whole(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "rotina-notion.md"
    deps._save_atomically(target)("# Notion\n")  # pyright: ignore[reportPrivateUsage]
    assert target.read_text(encoding="utf-8") == "# Notion\n"
    assert not target.with_suffix(".tmp").exists()


@pytest.mark.unit
def test_health_tools_need_the_url_and_the_password(monkeypatch: pytest.MonkeyPatch) -> None:
    def names() -> set[str]:
        for cached in (deps.get_settings, deps.get_health, deps.get_tools):
            cached.cache_clear()
        return {t.spec.name for t in deps.get_tools().values()}

    assert deps.get_health() is None
    assert "health_exam" not in names()
    monkeypatch.setenv("BYTE_SAUDE_URL", "http://saude:8100")
    assert "health_exam" not in names()  # no password yet
    monkeypatch.setenv("BYTE_SAUDE_PASSWORD", "pw")
    assert {"health_exam", "health_alerts"} <= names()


@pytest.mark.unit
def test_a_missing_extra_degrades_the_device_and_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_TUYA_LIGHTS", LAMP)
    monkeypatch.setitem(sys.modules, "app.adapters.tuya.tuya_light", None)  # import fails
    assert isinstance(deps.get_light(), InMemoryLight)
    assert [(i.feature, i.reason) for i in deps.get_runtime_issues()] == [
        ("lights", "indisponível (ModuleNotFoundError)")
    ]


@pytest.mark.unit
def test_a_missing_embed_extra_means_no_embedder_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "app.adapters.fastembed.embedder", None)
    assert deps.get_embedder() is None
    assert deps.get_indexer() is None
    assert [i.feature for i in deps.get_runtime_issues()] == ["embeddings"]


@pytest.mark.unit
def test_missing_provider_key_gives_models_that_fail_politely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BYTE_OPENAI_API_KEY")
    assert isinstance(deps.get_chat_model(), UnavailableChatModel)
    assert isinstance(deps.get_live_port(), UnavailableLive)


@pytest.mark.unit
def test_a_configured_camera_builds_the_hub_and_registers_its_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "BYTE_CAMERAS",
        '[{"name": "sala", "host": "192.168.0.9", "user": "admin", "password": "pw"}]',
    )
    hub = deps.get_camera_hub()
    assert hub is not None
    assert hub.names() == ("sala",)
    assert "camera_snapshot" in {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_live_off_without_go2rtc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_CAMERAS", '[{"name": "sala", "host": "192.168.0.9"}]')
    assert deps.get_camera_live() is None
    assert "open_camera_live" not in {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_live_needs_cameras_and_go2rtc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_CAMERAS", '[{"name": "sala", "host": "192.168.0.9"}]')
    monkeypatch.setenv("BYTE_GO2RTC_URL", "http://go2rtc:1984")
    live = deps.get_camera_live()
    assert live is not None and live.names() == ("sala",)
    assert {"open_camera_live", "move_camera"} <= {t.spec.name for t in deps.get_tools().values()}


@pytest.mark.unit
def test_no_cameras_means_no_hub_and_no_snapshot_tool() -> None:
    assert deps.get_camera_hub() is None
    assert "camera_snapshot" not in {t.spec.name for t in deps.get_tools().values()}


def clear_voices() -> None:
    for cached in (
        deps.get_settings,
        deps.get_local_speech,
        deps.get_speech,
        deps.get_alarm_speech,
        deps.get_gemini,
        deps.get_diagnostics,
        deps.get_runtime_issues,
    ):
        cached.cache_clear()


@pytest.mark.unit
def test_reminders_keep_the_local_voice_by_default() -> None:
    clear_voices()
    assert deps.get_settings().speech_provider == "piper"
    assert deps.get_speech() is deps.get_local_speech() is deps.get_alarm_speech()


@pytest.mark.unit
def test_the_gemini_voice_wraps_the_local_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_SPEECH_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_GEMINI_API_KEY", "test")
    clear_voices()
    assert isinstance(deps.get_speech(), CachedSpeech)
    assert isinstance(deps.get_alarm_speech(), CachedSpeech)


@pytest.mark.unit
async def test_the_gemini_voice_without_a_key_is_the_local_one_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_SPEECH_PROVIDER", "gemini")
    monkeypatch.delenv("BYTE_GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(deps, "get_weather", UnavailableWeather)
    clear_voices()
    assert deps.get_speech() is deps.get_local_speech()
    report = await deps.get_diagnostics().run()
    check = next(c for c in report.checks if c.key == "speech")
    assert (check.status, check.reason) == ("degraded", "falta BYTE_GEMINI_API_KEY")


@pytest.mark.unit
async def test_the_diagnostic_of_the_voice_never_calls_google(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_SPEECH_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_GEMINI_API_KEY", "test")
    clear_voices()
    monkeypatch.setattr(deps, "get_weather", UnavailableWeather)
    monkeypatch.setattr(deps, "get_speech", lambda: pytest.fail("the network voice was probed"))
    report = await deps.get_diagnostics().run()
    check = next(c for c in report.checks if c.key == "speech")
    assert check.status == "degraded"
    assert "BYTE_PIPER_MODEL" in check.reason
