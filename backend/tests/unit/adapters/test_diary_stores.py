from __future__ import annotations

import asyncio
import json
import stat
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_diary import JsonDiary
from app.adapters.memory.in_memory_diary import InMemoryDiary
from app.domain.exceptions import DiaryError
from tests.contracts.diary_contract import AT, LONG_AGO, DiaryContract, entry

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


class TestInMemoryDiary(DiaryContract):
    def make(self) -> InMemoryDiary:
        return InMemoryDiary()


class TestJsonDiary(DiaryContract):
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path: Path) -> None:
        self.dir = tmp_path / "data" / "diary"

    def make(self) -> JsonDiary:
        return JsonDiary(self.dir)

    async def test_one_private_file_per_local_month(self) -> None:
        local = timezone(timedelta(hours=-3))
        diary = self.make()
        await diary.add(entry("a", datetime(2026, 12, 31, 23, 0, tzinfo=local)))  # january in UTC
        await diary.add(entry("b", datetime(2027, 1, 1, 0, 30, tzinfo=local)))
        files = sorted(self.dir.iterdir())
        assert [f.name for f in files] == ["2026-12.json", "2027-01.json"]
        assert stat.S_IMODE(self.dir.stat().st_mode) == 0o700
        assert {stat.S_IMODE(f.stat().st_mode) for f in files} == {0o600}

    async def test_survives_a_restart_and_the_last_delete_takes_the_file(self) -> None:
        await self.make().add(entry("a"))
        await self.make().remove("a")
        assert list(self.dir.iterdir()) == []

    async def test_entries_added_at_once_are_all_kept(self) -> None:
        diary = self.make()
        await asyncio.gather(*(diary.add(entry(str(i))) for i in range(10)))
        assert len(await diary.list(LONG_AGO)) == 10

    @pytest.mark.parametrize(
        "content",
        ["{not json", "{}", json.dumps([{"id": "x"}]), "null"],
        ids=["syntax", "shape", "field", "null"],
    )
    async def test_an_unreadable_month_is_never_replaced(self, content: str) -> None:
        self.dir.mkdir(parents=True)
        path = self.dir / "2026-12.json"
        path.write_text(content, encoding="utf-8")
        diary = self.make()
        with pytest.raises(DiaryError, match="diário"):
            await diary.add(entry("a"))
        with pytest.raises(DiaryError):
            await diary.list(AT)
        with pytest.raises(DiaryError):  # not "unknown": it may be in there
            await diary.remove("a")
        assert path.read_text(encoding="utf-8") == content
        assert list(self.dir.iterdir()) == [path]

    async def test_a_bad_old_month_does_not_hide_the_recent_ones(self) -> None:
        diary = self.make()
        await diary.add(entry("a"))
        (self.dir / "2025-01.json").write_text("{", encoding="utf-8")
        assert [e.id for e in await diary.list(AT)] == ["a"]
        await diary.remove("a")

    async def test_an_unwritable_folder_is_a_diary_error(self) -> None:
        self.dir.parent.mkdir(parents=True)
        self.dir.write_text("a file where the folder goes", encoding="utf-8")
        with pytest.raises(DiaryError):
            await self.make().add(entry("a"))
