from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.config import load_settings

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BYTE_API_TOKEN", "k" * 32)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("BYTE_BRIEFING_TIME", raising=False)
    monkeypatch.delenv("BYTE_BRIEFING_DAYS", raising=False)


def test_briefing_is_off_by_default() -> None:
    assert load_settings().briefing_time is None


def test_briefing_time_and_days_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_BRIEFING_TIME", "07:30")
    monkeypatch.setenv("BYTE_BRIEFING_DAYS", "0, 2,4")
    settings = load_settings()
    assert str(settings.briefing_time) == "07:30:00"
    assert settings.briefing_day_set() == {0, 2, 4}


def test_bad_briefing_days_degrade_to_every_day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_BRIEFING_DAYS", "1,7")
    settings = load_settings()
    assert settings.briefing_days == "0,1,2,3,4,5,6"
    assert [i.field for i in settings.issues] == ["briefing_days"]
