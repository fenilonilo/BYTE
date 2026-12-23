from __future__ import annotations

import stat
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_state import JsonState
from app.adapters.memory.in_memory_state import InMemoryState
from app.domain.exceptions import StateError
from tests.contracts.state_contract import StateContract

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.unit
class TestInMemoryState(StateContract):
    def make(self) -> InMemoryState:
        return InMemoryState()


@pytest.mark.unit
class TestJsonState(StateContract):
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path: Path) -> None:
        self.dir = tmp_path / "state"

    def make(self) -> JsonState:
        return JsonState(self.dir)


# blocking file calls in these async tests are on a local temp folder
# ruff: noqa: ASYNC240
def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.unit
async def test_values_survive_a_restart_and_are_private(tmp_path: Path) -> None:
    folder = tmp_path / "state"
    folder.mkdir(mode=0o755)
    await JsonState(folder).write("missed", {"a": "é"})
    assert await JsonState(folder).read("missed") == {"a": "é"}
    assert (_mode(folder), _mode(folder / "missed.json")) == (0o700, 0o600)


@pytest.mark.unit
@pytest.mark.parametrize("content", ["{not json", "[1, 2]"])
async def test_a_corrupt_file_is_set_aside(tmp_path: Path, content: str) -> None:
    (tmp_path / "notices.json").write_text(content, encoding="utf-8")
    assert await JsonState(tmp_path).read("notices") == {}
    (aside,) = tmp_path.glob("notices.json.corrupt-*")
    assert aside.read_text(encoding="utf-8") == content


@pytest.mark.unit
async def test_an_unreadable_file_is_a_domain_error(tmp_path: Path) -> None:
    (tmp_path / "notices.json").mkdir()
    with pytest.raises(StateError):
        await JsonState(tmp_path).read("notices")
