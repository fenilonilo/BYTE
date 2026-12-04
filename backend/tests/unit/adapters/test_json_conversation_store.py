from __future__ import annotations

import asyncio
import json
import stat
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_conversation_store import JsonConversationStore
from app.api import deps
from app.domain.entities import Message
from tests.contracts.conversation_store_contract import ConversationStorePortContract, msg

if TYPE_CHECKING:
    from pathlib import Path


class Gate:
    """A fake `sleep`: the debounce waits until the test opens it."""

    def __init__(self) -> None:
        self.event = asyncio.Event()
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        await self.event.wait()


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)
    await asyncio.sleep(0.05)  # lets the write thread finish


@pytest.mark.unit
class TestJsonConversationStore(ConversationStorePortContract):
    @pytest.fixture(autouse=True)
    def _tmp(self, tmp_path: Path) -> None:
        self.tmp = tmp_path

    def make(self) -> JsonConversationStore:
        return JsonConversationStore(self.tmp / "c.json", sleep=Gate())

    async def test_round_trip_every_message_shape(self) -> None:
        path = self.tmp / "c.json"
        ts = datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=timezone(timedelta(hours=-3)))
        msgs = [
            Message("a", "user", 'olá, ação — "aspas"\n', ts),
            Message("b", "assistant", "", datetime(2026, 1, 2, 3, 4, tzinfo=UTC)),
            Message("c", "tool", "x" * 5000, datetime(2026, 1, 2, 3, 4)),
        ]
        store = JsonConversationStore(path, sleep=Gate())
        await store.append("c1", msgs)
        await store.aclose()
        again = JsonConversationStore(path)
        assert await again.recent("c1", 20) == tuple(msgs)

    async def test_lru_eviction_survives_restart(self) -> None:
        path = self.tmp / "c.json"
        store = JsonConversationStore(path, max_conversations=2, sleep=Gate())
        await store.append("a", [msg(1)])
        await store.append("b", [msg(2)])
        await store.recent("a", 20)
        await store.append("c", [msg(3)])
        await store.aclose()
        again = JsonConversationStore(path, max_conversations=2)
        assert await again.recent("b", 20) == ()
        assert [m.id for m in await again.recent("a", 20)] == ["m1"]
        assert [m.id for m in await again.recent("c", 20)] == ["m3"]

    async def test_per_conversation_cap_keeps_the_newest(self) -> None:
        store = JsonConversationStore(self.tmp / "c.json", max_messages=3, sleep=Gate())
        await store.append("a", [msg(i) for i in range(1, 6)])
        assert [m.id for m in await store.recent("a", 20)] == ["m3", "m4", "m5"]

    async def test_corrupt_file_is_set_aside_and_store_starts_empty(self) -> None:
        path = self.tmp / "c.json"
        path.write_text("{not json", encoding="utf-8")
        store = JsonConversationStore(path, sleep=Gate())
        assert await store.recent("a", 20) == ()
        assert not path.exists()
        assert len(list(self.tmp.glob("c.json.corrupt-*"))) == 1
        await store.append("a", [msg(1)])
        assert [m.id for m in await store.recent("a", 20)] == ["m1"]

    async def test_wrong_shape_counts_as_corrupt(self) -> None:
        path = self.tmp / "c.json"
        path.write_text(json.dumps({"a": [{"id": "x"}]}), encoding="utf-8")
        store = JsonConversationStore(path, sleep=Gate())
        assert await store.recent("a", 20) == ()
        assert len(list(self.tmp.glob("c.json.corrupt-*"))) == 1

    async def test_writes_are_debounced_into_one(self) -> None:
        path = self.tmp / "c.json"
        gate = Gate()
        store = JsonConversationStore(path, sleep=gate)
        for i in range(1, 4):
            await store.append("a", [msg(i)])
        await settle()
        assert not path.exists()
        assert gate.calls == [1.0]
        gate.event.set()
        await settle()
        assert [m["id"] for m in json.loads(path.read_text())["a"]] == ["m1", "m2", "m3"]
        await store.aclose()

    async def test_aclose_flushes_pending_writes(self) -> None:
        path = self.tmp / "c.json"
        store = JsonConversationStore(path, sleep=Gate())
        await store.append("a", [msg(1)])
        assert not path.exists()
        await store.aclose()
        assert path.exists()

    async def test_aclose_without_changes_writes_nothing(self) -> None:
        path = self.tmp / "c.json"
        await JsonConversationStore(path).aclose()
        assert not path.exists()

    async def test_file_is_owner_only(self) -> None:
        path = self.tmp / "c.json"
        store = JsonConversationStore(path, sleep=Gate())
        await store.append("a", [msg(1)])
        await store.aclose()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    async def test_unwritable_path_does_not_raise(self) -> None:
        blocker = self.tmp / "file"
        blocker.write_text("x")
        store = JsonConversationStore(blocker / "c.json", sleep=Gate())
        await store.append("a", [msg(1)])
        await store.aclose()
        assert [m.id for m in await store.recent("a", 20)] == ["m1"]


@pytest.mark.unit
def test_get_store_picks_the_adapter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", "k" * 32)
    monkeypatch.setenv("BYTE_OPENAI_API_KEY", "sk-test")
    assert type(deps.get_store()).__name__ == "InMemoryConversationStore"
    deps.get_settings.cache_clear()
    deps.get_store.cache_clear()
    monkeypatch.setenv("BYTE_CONVERSATIONS_PATH", str(tmp_path / "c.json"))
    assert isinstance(deps.get_store(), JsonConversationStore)
