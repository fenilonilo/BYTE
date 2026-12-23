from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.domain.exceptions import ConfigError
from app.domain.reminders import Reminder, ReminderKind
from tests.contracts.reminder_store_contract import AT, ReminderStoreContract, reminder

if TYPE_CHECKING:
    from pathlib import Path


class TestJsonReminderStore(ReminderStoreContract):
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path: Path) -> None:
        self.path = tmp_path / "data" / "reminders.json"

    def make(self) -> JsonReminderStore:
        return JsonReminderStore(self.path)

    async def test_survives_a_restart(self) -> None:
        await self.make().put(reminder("a"))
        assert [r.id for r in await self.make().all()] == ["a"]

    def test_corrupt_file_refuses_to_boot(self) -> None:
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ConfigError, match="reminders"):
            self.make()

    async def test_round_trips_phone_fallback_off(self) -> None:
        r = Reminder("d", "documento", AT, ReminderKind.REMINDER, phone_fallback=False)
        await self.make().put(r)
        assert await self.make().all() == (r,)

    async def test_old_file_without_phone_fallback_keeps_it_on(self) -> None:
        self.path.parent.mkdir(parents=True)
        old = {"id": "a", "text": "t", "at": AT.isoformat(), "kind": "lembrete", "expires_at": None}
        self.path.write_text(json.dumps([old]), encoding="utf-8")
        assert [r.phone_fallback for r in await self.make().all()] == [True]

    async def test_round_trips_a_question_and_old_files_have_none(self) -> None:
        r = Reminder("auto-study-1", "Terminou?", AT, ReminderKind.REMINDER, ask=True)
        await self.make().put(r)
        assert await self.make().all() == (r,)
        old = {"id": "a", "text": "t", "at": AT.isoformat(), "kind": "lembrete", "expires_at": None}
        self.path.write_text(json.dumps([old]), encoding="utf-8")
        assert [x.ask for x in await self.make().all()] == [False]
