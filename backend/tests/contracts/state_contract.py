from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pytest

from app.domain.exceptions import StateError

if TYPE_CHECKING:
    from app.ports.state import StatePort


class StateContract(ABC):
    """Every StatePort adapter must pass this. `make()` returns an empty store."""

    @abstractmethod
    def make(self) -> StatePort: ...

    async def test_absent_key_reads_empty(self) -> None:
        assert await self.make().read("notices") == {}

    async def test_write_replaces_the_whole_value(self) -> None:
        state = self.make()
        await state.write("notices", {"a": 1, "b": ["x"]})
        await state.write("notices", {"b": ["y"]})
        assert await state.read("notices") == {"b": ["y"]}

    async def test_keys_do_not_share_a_value(self) -> None:
        state = self.make()
        await state.write("notices", {"a": 1})
        assert await state.read("missed") == {}

    async def test_a_read_value_is_a_copy(self) -> None:
        state = self.make()
        await state.write("notices", {"b": ["x"]})
        (await state.read("notices"))["b"] = []
        assert await state.read("notices") == {"b": ["x"]}

    @pytest.mark.parametrize("key", ["", "../x", "A", "x" * 33, "a\n"])
    async def test_bad_key_is_refused(self, key: str) -> None:
        with pytest.raises(StateError):
            await self.make().read(key)
        with pytest.raises(StateError):
            await self.make().write(key, {})
