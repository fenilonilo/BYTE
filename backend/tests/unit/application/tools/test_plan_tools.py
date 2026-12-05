from __future__ import annotations

from datetime import datetime

import pytest

from app.adapters.memory.in_memory_plans import InMemoryPlans
from app.application.tools.plans import TodayCard, UpdateCard
from app.domain.exceptions import PlanError, ToolArgumentError
from tests.fakes.plans import GO, RUN

pytestmark = pytest.mark.unit


def clock() -> datetime:
    return datetime(2026, 12, 8, 12, 0)  # Tuesday: Dia 7, week 2 (no running on Tuesday)


def make() -> InMemoryPlans:
    return InMemoryPlans({"go": GO, "corrida": RUN})


async def test_today_go_is_short_and_spoken() -> None:
    out = await TodayCard(make(), clock).execute({"front": "go"}, "k")
    assert out.startswith("Dia 7, contapalavras.")
    assert "Mínimo: 1 teste passando." in out
    assert len(out) <= 400


async def test_today_card_for_another_day_and_corrida() -> None:
    out = await TodayCard(make(), clock).execute({"front": "Corrida", "date": "2026-12-09"}, "k")
    assert out.startswith("Semana 2:")


async def test_today_card_without_card_says_so() -> None:
    tool = TodayCard(make(), clock)
    assert await tool.execute({"front": "corrida"}, "k") == "sem corrida em 08/12"
    out = await tool.execute({"front": "go", "date": "2026-12-12"}, "k")
    assert out == "sem card de Go em 12/12"


async def test_today_card_rejects_unknown_front_and_reports_missing_file() -> None:
    with pytest.raises(ToolArgumentError):
        await TodayCard(make(), clock).execute({"front": "yoga"}, "k")
    with pytest.raises(PlanError):
        await TodayCard(InMemoryPlans({}), clock).execute({"front": "go"}, "k")


async def test_update_go_card_keeps_a_backup() -> None:
    plans = make()
    args = {"front": "go", "date": "2026-12-08", "new_text": "só revisar"}
    assert await UpdateCard(plans).execute(args, "k") == "card de go de 08/12 atualizado"
    assert "só revisar" in plans.texts["go"]
    assert plans.backups == [("go", GO)]


async def test_update_corrida_row() -> None:
    plans = make()
    await UpdateCard(plans).execute(
        {"front": "corrida", "date": "2026-12-07", "new_text": "**caminhar 20 min**"}, "k"
    )
    assert "| **caminhar 20 min** |" in plans.texts["corrida"]


def test_update_card_confirms_and_summarizes() -> None:
    tool = UpdateCard(make())
    assert tool.spec.requires_confirmation
    assert tool.summarize({"front": "go", "date": "2026-12-08"}) == "Alterar o card de go de 08/12"
