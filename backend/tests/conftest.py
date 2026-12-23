from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.api import deps

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# every `lru_cache` factory: a listed-by-hand set misses one and it keeps another's singletons
_CACHED = tuple(f for f in vars(deps).values() if hasattr(f, "cache_clear"))


@pytest.fixture(autouse=True)
def no_brasilapi(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The briefing and Hoje ask for holidays: never the real vendor, never the repo's state."""
    monkeypatch.setattr("app.adapters.brasilapi.holidays.URL", "http://127.0.0.1:9/{year}")
    monkeypatch.setenv("BYTE_STATE_DIR", str(tmp_path / "state"))


@pytest.fixture(autouse=True)
def no_conversation_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that boot the app must not write `data/conversations.json`."""
    monkeypatch.setenv("BYTE_CONVERSATIONS_PATH", "memory")


@pytest.fixture(autouse=True)
def no_parcels_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The parcel loop runs on boot: never on the repo's `data/`."""
    monkeypatch.setenv("BYTE_PARCELS_PATH", str(tmp_path / "parcels.json"))


@pytest.fixture(autouse=True)
def no_parcel_tracker(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key in the developer's own settings file must never reach the real tracker."""
    monkeypatch.setattr("app.adapters.pacotevicio.tracker.URL", "http://127.0.0.1:9/")


@pytest.fixture(autouse=True)
def no_gmail(monkeypatch: pytest.MonkeyPatch) -> None:
    """A login of the developer's own must never reach the real mailbox."""
    for name in ("API", "TOKEN_URL"):
        monkeypatch.setattr(f"app.adapters.google.gmail_orders.{name}", "http://127.0.0.1:9/")


@pytest.fixture(autouse=True)
def clear_dependency_caches() -> Iterator[None]:
    """`lru_cache` singletons must not leak between tests."""
    for fn in _CACHED:
        fn.cache_clear()
    yield
    for fn in _CACHED:
        fn.cache_clear()
