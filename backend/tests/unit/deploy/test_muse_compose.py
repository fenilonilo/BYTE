from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "docker-compose.muse.yml"


def _services() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def test_bridge_is_loopback_only_with_its_own_env_and_locked_down() -> None:
    bridge = _services()["muse-bridge"]
    assert all(p.startswith("127.0.0.1:") for p in bridge["ports"])
    assert bridge["env_file"] == ["deploy/muse-bridge/.env"]
    assert "${" not in yaml.safe_dump(bridge)
    assert bridge["read_only"] is True
    assert bridge["cap_drop"] == ["ALL"]
    assert bridge["networks"] == ["muse"]


def test_api_stays_off_the_bridge_network_and_does_not_depend_on_it() -> None:
    api = _services()["api"]
    assert "muse" not in api.get("networks", [])
    assert "muse-bridge" not in (api.get("depends_on") or {})


def test_bridge_env_file_is_gitignored() -> None:
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert "deploy/muse-bridge/.env" in lines
