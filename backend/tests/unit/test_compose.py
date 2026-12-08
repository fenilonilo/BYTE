from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

COMPOSE = Path(__file__).resolve().parents[3] / "docker-compose.yml"


def test_compose_parses_and_ntfy_stays_on_loopback_and_denies_by_default() -> None:
    services = yaml.safe_load(COMPOSE.read_text())["services"]
    ntfy = services["ntfy"]
    assert ntfy["ports"] == ["127.0.0.1:2586:80"]
    assert ntfy["environment"]["NTFY_AUTH_DEFAULT_ACCESS"] == "deny-all"
    assert services["api"]["environment"]["BYTE_NTFY_URL"].endswith("http://ntfy:80/byte}")
