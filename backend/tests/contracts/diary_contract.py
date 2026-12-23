from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.domain.diary import DiaryEntry
from app.domain.exceptions import DiaryNotFoundError

if TYPE_CHECKING:
    from app.ports.diary import DiaryPort

AT = datetime(2026, 12, 23, 21, 0, tzinfo=UTC)
LONG_AGO = AT - timedelta(days=400)


def entry(eid: str, at: datetime = AT, text: str = "dia cheio, ação demais") -> DiaryEntry:
    return DiaryEntry(eid, at, text, "dia cheio")


class DiaryContract(ABC):
    """Every DiaryPort adapter must pass this. `make()` returns an empty diary."""

    @abstractmethod
    def make(self) -> DiaryPort: ...

    async def test_lists_newest_first_across_months(self) -> None:
        diary = self.make()
        await diary.add(entry("b", AT - timedelta(days=40)))
        await diary.add(entry("c"))
        await diary.add(entry("a", AT - timedelta(days=1)))
        assert [e.id for e in await diary.list(LONG_AGO)] == ["c", "a", "b"]

    async def test_since_is_inclusive_and_leaves_older_out(self) -> None:
        diary = self.make()
        await diary.add(entry("old", AT - timedelta(seconds=1)))
        await diary.add(entry("new"))
        assert [e.id for e in await diary.list(AT)] == ["new"]

    async def test_round_trips_every_field(self) -> None:
        diary = self.make()
        await diary.add(entry("a"))
        assert await diary.list(LONG_AGO) == (entry("a"),)

    async def test_an_id_already_stored_is_left_as_it_is(self) -> None:
        diary = self.make()
        await diary.add(entry("a", text="primeiro"))
        await diary.add(entry("a", text="segundo"))
        assert [e.text for e in await diary.list(LONG_AGO)] == ["primeiro"]

    async def test_remove(self) -> None:
        diary = self.make()
        await diary.add(entry("a"))
        await diary.add(entry("b"))
        await diary.remove("a")
        assert [e.id for e in await diary.list(LONG_AGO)] == ["b"]

    async def test_remove_unknown_raises(self) -> None:
        with pytest.raises(DiaryNotFoundError):
            await self.make().remove("nope")
