from __future__ import annotations

from datetime import time
from typing import TYPE_CHECKING

import pytest

from app.config import MIN_TOKEN_LENGTH, load_settings, provider_problem
from app.domain.exceptions import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

GOOD_TOKEN = "k" * MIN_TOKEN_LENGTH


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No .env in the working directory and no BYTE_* variables from the machine."""
    monkeypatch.chdir(tmp_path)
    for name in ("BYTE_API_TOKEN", "BYTE_OPENAI_API_KEY", "BYTE_CHAT_MODEL", "BYTE_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.unit
def test_valid_environment_loads_with_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    settings = load_settings()
    assert settings.api_token.get_secret_value() == GOOD_TOKEN
    assert settings.chat_model == "gpt-4.1-mini"
    assert settings.log_level == "INFO"


@pytest.mark.unit
def test_short_token_refuses_to_boot_without_echoing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", "short-secret")
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    with pytest.raises(ConfigError) as info:
        load_settings()
    assert "api_token" in str(info.value)
    assert "short-secret" not in str(info.value)


@pytest.mark.unit
def test_empty_openai_key_leaves_the_model_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "")
    settings = load_settings()
    assert provider_problem(settings, "openai") == "modelo indisponível: falta BYTE_OPENAI_API_KEY"


@pytest.mark.unit
def test_missing_secrets_are_named(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError, match="api_token"):
        load_settings()
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    assert provider_problem(load_settings(), "openai") is not None


@pytest.mark.unit
def test_unknown_log_level_falls_back_and_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("BYTE_LOG_LEVEL", "LOUD")
    settings = load_settings()
    assert settings.log_level == "INFO"
    assert [(i.field, i.env_name) for i in settings.issues] == [("log_level", "BYTE_LOG_LEVEL")]
    assert "LOUD" not in repr(settings.issues)


@pytest.mark.unit
def test_gemini_live_provider_needs_its_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("BYTE_LIVE_PROVIDER", "gemini")
    assert provider_problem(load_settings(), "gemini") == (
        "modelo indisponível: falta BYTE_GEMINI_API_KEY"
    )
    monkeypatch.setenv("BYTE_GEMINI_API_KEY", "g-test")
    assert provider_problem(load_settings(), "gemini") is None


@pytest.mark.unit
def test_google_only_boots_without_an_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_CHAT_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_LIVE_PROVIDER", "gemini")
    monkeypatch.setenv("BYTE_GEMINI_API_KEY", "g-test")
    assert load_settings().openai_api_key is None


@pytest.mark.unit
@pytest.mark.parametrize(("raw", "ok"), [("20", True), ("0", True), ("100", True), ("101", False)])
def test_live_duck_percent_is_bounded(monkeypatch: pytest.MonkeyPatch, raw: str, ok: bool) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("BYTE_LIVE_DUCK_PERCENT", raw)
    if ok:
        assert load_settings().live_duck_percent == int(raw)
    else:
        settings = load_settings()
        assert settings.live_duck_percent == 20
        assert [i.field for i in settings.issues] == ["live_duck_percent"]


@pytest.mark.unit
def test_unknown_timezone_refuses_to_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    assert load_settings().timezone == "America/Sao_Paulo"
    monkeypatch.setenv("BYTE_TIMEZONE", "Mars/Olympus")
    settings = load_settings()
    assert settings.timezone == "America/Sao_Paulo"
    assert [i.field for i in settings.issues] == ["timezone"]


@pytest.mark.unit
def test_weather_home_defaults_to_goiania_and_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    assert load_settings().weather_home == "Goiânia, GO"
    monkeypatch.setenv("BYTE_WEATHER_HOME", "Florianópolis, SC")
    assert load_settings().weather_home == "Florianópolis, SC"


@pytest.mark.unit
def test_settings_read_root_env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # compose keeps .env at the repo root; the backend runs from backend/
    (tmp_path / ".env").write_text(f"BYTE_API_TOKEN={GOOD_TOKEN}\nBYTE_OPENAI_API_KEY=sk-test\n")
    (tmp_path / "backend").mkdir()
    monkeypatch.chdir(tmp_path / "backend")
    assert load_settings().api_token.get_secret_value() == GOOD_TOKEN


@pytest.mark.unit
def test_several_bad_fields_all_degrade_and_malformed_json_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("BYTE_BLOCK_ALERTS", "go@99:99@0")
    monkeypatch.setenv("BYTE_WEEKLY_REPORT", "nope")
    monkeypatch.setenv("BYTE_FINFLOW_TIMEOUT", "abc")
    monkeypatch.setenv("BYTE_TUYA_LIGHTS", "{not json")
    settings = load_settings()
    assert settings.block_alerts == ""
    assert settings.finflow_timeout == 8.0
    assert settings.tuya_lights == {}
    assert {i.field for i in settings.issues} == {
        "block_alerts",
        "weekly_report",
        "finflow_timeout",
        "tuya_lights",
    }


@pytest.mark.unit
def test_a_bad_token_stays_fatal_even_next_to_other_bad_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", "short")
    monkeypatch.setenv("BYTE_LOG_LEVEL", "LOUD")
    with pytest.raises(ConfigError, match="api_token"):
        load_settings()


@pytest.mark.unit
def test_cameras_parse_from_json_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("BYTE_CAMERAS", '[{"name":"garagem","host":"192.168.0.47"}]')
    camera = load_settings().camera_list()[0]
    assert camera.name == "garagem"
    assert camera.onvif_port == 8899


@pytest.mark.unit
def test_go2rtc_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    assert load_settings().go2rtc_url is None
    monkeypatch.setenv("BYTE_GO2RTC_URL", "http://go2rtc:1984")
    assert load_settings().go2rtc_url == "http://go2rtc:1984"


@pytest.mark.unit
def test_cameras_default_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", GOOD_TOKEN)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("BYTE_CAMERAS", raising=False)
    assert load_settings().camera_list() == ()


@pytest.mark.unit
def test_bad_quiet_hours_are_an_issue_not_a_boot_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", "x" * 32)
    monkeypatch.setenv("BYTE_QUIET_HOURS", "22h")
    settings = load_settings()
    assert settings.quiet_window() is None
    assert [i.field for i in settings.issues] == ["quiet_hours"]
    monkeypatch.setenv("BYTE_QUIET_HOURS", "22:00-07:00")
    assert load_settings().quiet_window() == (time(22), time(7))
