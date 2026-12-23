from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from app.api import deps

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_CACHED = (
    deps.get_settings,
    deps.get_camera_hub,
    deps.get_camera_port,
    deps.get_camera_live,
    deps.get_live_video,
    deps.get_logger,
    deps.get_store,
    deps.get_pending,
    deps.get_light,
    deps.get_climate,
    deps.get_music,
    deps.get_calendar,
    deps.get_expenses,
    deps.get_known_uris,
    deps.get_ducker,
    deps.get_scenes,
    deps.get_tools,
    deps.get_embedder,
    deps.get_knowledge,
    deps.get_indexer,
    deps.get_project_session,
    deps.get_claude_bridge,
    deps.get_lynus,
    deps.get_terminal_slot,
    deps.get_runner,
    deps.get_openai,
    deps.get_chat_model,
    deps.get_live_slot,
    deps.get_live_port,
    deps.routine_indexed,
    deps.get_routine_sync,
    deps.get_notion,
    deps.get_runtime_issues,
    deps.get_diagnostics,
    deps.get_push,
    deps.get_health,
    deps.get_host_status,
    deps.get_plans,
    deps.get_speech,
    deps.get_wall_clock,
    deps.get_state,
    deps.get_presence,
    deps.get_notice_desk,
    deps.get_questions,
    deps.get_holiday_port,
    deps.get_holiday_calendar,
)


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
def clear_dependency_caches() -> Iterator[None]:
    """`lru_cache` singletons must not leak between tests."""
    for fn in _CACHED:
        fn.cache_clear()
    yield
    for fn in _CACHED:
        fn.cache_clear()
