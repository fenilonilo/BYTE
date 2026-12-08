from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml

from app.api import deps
from app.config import load_settings

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.unit

OVERRIDE = Path(__file__).resolve().parents[3] / "docker-compose.organizacao.yml"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BYTE_API_TOKEN", "k" * 32)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("BYTE_PLANS_DIR", raising=False)
    monkeypatch.delenv("BYTE_BLOCK_ALERTS", raising=False)
    deps.get_settings.cache_clear()
    deps.get_plans.cache_clear()
    yield
    deps.get_settings.cache_clear()
    deps.get_plans.cache_clear()


def test_plans_are_off_by_default() -> None:
    assert load_settings().plans_dir == ""
    assert deps.get_plans() is None
    assert deps.get_block_alerts() == ()


def test_missing_directory_means_no_plans_and_no_alerts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_PLANS_DIR", "/does/not/exist")
    monkeypatch.setenv("BYTE_BLOCK_ALERTS", "go@18:55@0-4")
    assert deps.get_plans() is None
    assert deps.get_block_alerts() == ()
    assert deps.get_block_alert_runner() is None


def test_existing_directory_enables_plans_and_alerts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BYTE_PLANS_DIR", str(tmp_path))
    monkeypatch.setenv("BYTE_BLOCK_ALERTS", "go@18:55@0-4,corrida@17:55@0,2,4")
    assert deps.get_plans() is not None
    assert len(deps.get_block_alerts()) == 2


def test_bad_block_alerts_degrade_to_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_BLOCK_ALERTS", "go@99:99@0")
    settings = load_settings()
    assert settings.block_alerts == ""
    assert [i.field for i in settings.issues] == ["block_alerts"]


def test_override_mounts_the_folder_read_write_and_sets_the_dir() -> None:
    api = yaml.safe_load(OVERRIDE.read_text())["services"]["api"]
    assert api["environment"]["BYTE_PLANS_DIR"] == "/organizacao"
    assert api["volumes"][0].endswith(":/organizacao")
