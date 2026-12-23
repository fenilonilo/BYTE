from __future__ import annotations

from datetime import date, datetime

import pytest

from app.adapters.brasilapi.holidays import BrasilApiHolidays
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_state import InMemoryState
from app.api import deps
from app.application.holiday_calendar import HolidayCalendar
from app.application.tools.holidays import Holidays
from app.domain.exceptions import ToolArgumentError
from app.domain.holidays import Holiday
from tests.fakes.logger import RecordingLogger
from tests.fakes.world import TOKEN

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 9, 0)


def make(holidays: list[Holiday] | None = None) -> Holidays:
    port = InMemoryHolidays(holidays or [Holiday(date(2026, 12, 25), "Natal")])
    calendar = HolidayCalendar(port, InMemoryState(), lambda: NOW, RecordingLogger())
    return Holidays(calendar, lambda: NOW)


async def test_list_teach_and_forget() -> None:
    tool = make()
    assert await tool.execute({"action": "listar"}, "k") == (
        "Próximos feriados: Natal, sexta-feira, 25 de dezembro."
    )
    taught = await tool.execute(
        {"action": "ensinar", "date": "2026-12-28", "name": "Padroeira", "yearly": None}, "k"
    )
    assert taught == "Anotado: Padroeira, segunda-feira, 28 de dezembro."
    assert "Padroeira" in await tool.execute({"action": "listar"}, "k")
    assert await tool.execute({"action": "esquecer", "name": "padroeira"}, "k") == (
        "Esqueci o feriado padroeira."
    )


async def test_a_yearly_one_may_start_in_the_past() -> None:
    text = await make().execute(
        {"action": "ensinar", "date": "2026-10-24", "name": "Cidade", "yearly": True}, "k"
    )
    assert text == "Anotado: Cidade, sábado, 24 de outubro, todo ano."


async def test_forgetting_a_national_or_unknown_one_says_so() -> None:
    tool = make()
    assert await tool.execute({"action": "esquecer", "name": "natal"}, "k") == (
        "Natal é feriado nacional: só esqueço os que você me ensinou."
    )
    assert await tool.execute({"action": "esquecer", "name": "xyz"}, "k") == (
        "Não conheço um feriado local chamado xyz."
    )


async def test_an_empty_list_is_said() -> None:
    tool = make([Holiday(date(2025, 1, 1), "velho")])
    assert await tool.execute({"action": "listar"}, "k") == "Não sei de nenhum feriado pela frente."


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"action": "apagar"},
        {"action": "ensinar", "name": "x"},
        {"action": "ensinar", "date": "25/12", "name": "x"},
        {"action": "ensinar", "date": "2026-01-01", "name": "já foi"},
        {"action": "ensinar", "date": "2026-12-28", "name": "x" * 81},
        {"action": "esquecer"},
    ],
)
async def test_bad_arguments(args: dict[str, object]) -> None:
    with pytest.raises(ToolArgumentError):
        await make().execute(args, "k")


def test_the_tool_is_in_agenda_with_one_sentence() -> None:
    assert Holidays.spec.name == "holidays"
    assert Holidays.spec.segment == "agenda"
    assert Holidays.spec.description.count(".") == 1


def test_the_app_wires_one_calendar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_API_TOKEN", TOKEN)
    deps.get_action_scheduler.cache_clear()
    calendar = deps.get_holiday_calendar()
    assert isinstance(deps.get_holiday_port(), BrasilApiHolidays)
    assert deps.get_tools().get("holidays").spec.segment == "agenda"
    assert deps.get_action_scheduler()._holidays is calendar  # pyright: ignore[reportPrivateUsage]
