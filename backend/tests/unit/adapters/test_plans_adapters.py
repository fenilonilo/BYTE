from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.file_plans import FILES, FilePlans
from app.adapters.memory.in_memory_plans import InMemoryPlans
from app.domain.exceptions import PlanError
from tests.fakes.plans import GO

if TYPE_CHECKING:
    from pathlib import Path

    from app.ports.plans import PlansPort

pytestmark = pytest.mark.unit


def file_plans(tmp_path: Path) -> FilePlans:
    path = tmp_path / FILES["go"]
    path.parent.mkdir(parents=True)
    path.write_text(GO, encoding="utf-8")
    return FilePlans(tmp_path, lambda: datetime(2026, 12, 4, 21, 5, 9))


@pytest.fixture(params=["file", "memory"])
def plans(request: pytest.FixtureRequest, tmp_path: Path) -> PlansPort:
    if request.param == "file":
        return file_plans(tmp_path)
    return InMemoryPlans({"go": GO})


async def test_contract_read_write_and_unknown(plans: PlansPort) -> None:
    assert await plans.read("go") == GO
    await plans.write("go", "novo")
    assert await plans.read("go") == "novo"
    with pytest.raises(PlanError):
        await plans.read("corrida")  # no such file
    with pytest.raises(PlanError):
        await plans.read("yoga")


async def test_file_write_keeps_a_timestamped_backup(tmp_path: Path) -> None:
    plans = file_plans(tmp_path)
    await plans.write("go", "novo")
    folder = tmp_path / "golang"
    backup = folder / "PLANO-DIA-A-DIA.md.20261204-210509.bak"
    assert backup.read_text(encoding="utf-8") == GO
    assert (folder / "PLANO-DIA-A-DIA.md").read_text(encoding="utf-8") == "novo"
    assert not list(folder.glob("*.tmp"))


async def test_file_write_to_a_missing_plan_fails(tmp_path: Path) -> None:
    with pytest.raises(PlanError):
        await FilePlans(tmp_path).write("go", "x")


async def test_memory_keeps_the_old_text() -> None:
    plans = InMemoryPlans({"go": "a"})
    await plans.write("go", "b")
    assert plans.backups == [("go", "a")]
