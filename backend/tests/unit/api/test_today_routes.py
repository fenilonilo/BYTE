from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.memory.in_memory_actions import InMemoryActions
from app.adapters.memory.in_memory_calendar import InMemoryCalendar
from app.adapters.memory.in_memory_expenses import InMemoryExpenses
from app.adapters.memory.in_memory_holidays import InMemoryHolidays
from app.adapters.memory.in_memory_plans import InMemoryPlans
from app.adapters.memory.in_memory_routine import InMemoryRoutine
from app.adapters.memory.in_memory_state import InMemoryState
from app.api import deps
from app.api.today import router
from app.application.holiday_calendar import HolidayCalendar
from app.application.today import TodayTimeline
from app.domain.actions import Repeat, ScheduledAction
from app.domain.exceptions import CalendarError, ParcelStoreError
from app.domain.finance import Bill
from app.domain.parcels import Parcel, ParcelStatus
from app.domain.plans import BlockAlert
from app.domain.reminders import Reminder, ReminderKind
from app.domain.routine import RoutineTask
from app.domain.today import TodayItem, sort_items
from tests.fakes.logger import RecordingLogger
from tests.fakes.plans import GO
from tests.fakes.world import TOKEN, make_settings

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}
P = "/api/v1"
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)  # a Tuesday, "Dia 07" of the Go plan
DAY = NOW.date()


def clock() -> datetime:
    return NOW


class BrokenCalendar(InMemoryCalendar):
    async def list_events(self, day: date) -> tuple[object, ...]:  # type: ignore[override]
        raise CalendarError("down")


class Env:
    def __init__(self, tmp: Path, *, notion: bool = True, calendar: InMemoryCalendar | None = None):
        self.calendar = calendar or InMemoryCalendar()
        self.reminders = JsonReminderStore(tmp / "reminders.json")
        self.actions = InMemoryActions()
        self.expenses = InMemoryExpenses()
        self.routine = InMemoryRoutine(
            [
                RoutineTask(DAY, "19:00", 90, "Go inverte", "Go", "", "10 min", "", "page-a"),
                RoutineTask(DAY, "", None, "Ler", "Leitura", "Feita", "", "", "page-b"),
                RoutineTask(date(2026, 12, 9), "09:00", 60, "Amanhã", "Go", "", "", "", "page-c"),
            ]
        )
        self.plans = InMemoryPlans({"go": GO})
        self.log = RecordingLogger()
        self.timeline = TodayTimeline(
            self.calendar,
            self.reminders,
            self.actions,
            self.expenses,
            clock=clock,
            log=self.log,
            routine=self.routine if notion else None,
            alerts=(BlockAlert("go", time(18, 55), frozenset({1})),),
        )
        app = FastAPI()
        app.include_router(router, prefix=P)
        app.dependency_overrides[deps.get_settings] = make_settings
        app.dependency_overrides[deps.get_today] = lambda: self.timeline
        app.dependency_overrides[deps.get_routine_writer] = lambda: self.routine if notion else None
        app.dependency_overrides[deps.get_plans] = lambda: self.plans
        app.dependency_overrides[deps.get_wall_clock] = lambda: clock
        self.client = TestClient(app)


async def seed(env: Env) -> None:
    await env.calendar.create_event("k", "Dentista", datetime(2026, 12, 8, 9, 30, tzinfo=UTC), 45)
    await env.calendar.create_event("o", "Outro dia", datetime(2026, 12, 9, 9, 30, tzinfo=UTC), 45)
    soon = Reminder("r1", "Remédio", datetime(2026, 12, 8, 8, 0, tzinfo=UTC), ReminderKind.ALARM)
    later = Reminder("r2", "Amanhã", datetime(2026, 12, 9, 8, 0, tzinfo=UTC), ReminderKind.REMINDER)
    warn = Reminder("cal-x", "aviso", NOW, ReminderKind.REMINDER)
    for r in (soon, later, warn):
        await env.reminders.put(r)
    await env.actions.put(
        ScheduledAction(
            "a1",
            "set_light",
            {},
            datetime(2026, 12, 8, 22, 0, tzinfo=UTC),
            "apagar luz",
            Repeat.DAILY,
        )
    )
    env.expenses.add_bill(Bill("b1", "Luz", 18690, DAY))
    env.expenses.add_bill(Bill("b2", "Água", 5000, date(2026, 12, 20)))


async def test_today_merges_every_source_sorted(tmp_path: Path) -> None:
    env = Env(tmp_path)
    await seed(env)
    res = env.client.get(f"{P}/today", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert body["date"] == "2026-12-08"
    assert body["unavailable"] == []
    rows = [(i["time"], i["kind"], i["title"]) for i in body["items"]]
    assert rows == [
        (None, "bill", "Luz"),
        (None, "task", "Ler"),
        ("08:00", "alarm", "Remédio"),
        ("09:30", "event", "Dentista"),
        ("18:55", "alert", "Bloco de Go"),
        ("19:00", "task", "Go inverte"),
        ("22:00", "action", "apagar luz"),
    ]
    task = next(i for i in body["items"] if i["id"] == "page-a")
    assert (task["status"], task["detail"]) == ("Planejada", "10 min")
    assert next(i for i in body["items"] if i["id"] == "a1")["detail"] == "todo dia"
    assert next(i for i in body["items"] if i["id"] == "b1")["detail"] == "R$ 186,90"


async def test_failing_source_is_listed_not_fatal(tmp_path: Path) -> None:
    env = Env(tmp_path, calendar=BrokenCalendar())
    await seed(env)
    body = env.client.get(f"{P}/today", headers=AUTH).json()
    assert body["unavailable"] == ["calendar"]
    assert any(i["kind"] == "bill" for i in body["items"])
    assert env.log.events[-1][1] == "today.source_failed"


async def test_without_notion_the_tasks_are_just_absent(tmp_path: Path) -> None:
    env = Env(tmp_path, notion=False)
    body = env.client.get(f"{P}/today", headers=AUTH).json()
    assert body["unavailable"] == []
    assert [i["kind"] for i in body["items"]] == ["alert"]


def test_today_needs_the_token(tmp_path: Path) -> None:
    assert Env(tmp_path).client.get(f"{P}/today").status_code == 401


def test_status_route_checks_in(tmp_path: Path) -> None:
    env = Env(tmp_path)
    res = env.client.post(f"{P}/today/tasks/page-a/status", json={"status": "Mínima"}, headers=AUTH)
    assert res.status_code == 204
    assert env.routine.items["page-a"].status == "Mínima"


def test_status_route_rejects_unknown_status_and_id(tmp_path: Path) -> None:
    env = Env(tmp_path)
    url = f"{P}/today/tasks/page-a/status"
    assert env.client.post(url, json={"status": "Nada"}, headers=AUTH).status_code == 422
    bad = env.client.post(f"{P}/today/tasks/x y/status", json={"status": "Feita"}, headers=AUTH)
    assert bad.status_code == 422


def test_status_route_unknown_task_is_bad_gateway(tmp_path: Path) -> None:
    env = Env(tmp_path)
    res = env.client.post(f"{P}/today/tasks/nope/status", json={"status": "Feita"}, headers=AUTH)
    assert res.status_code == 502


def test_status_route_without_notion_is_503(tmp_path: Path) -> None:
    env = Env(tmp_path, notion=False)
    res = env.client.post(f"{P}/today/tasks/page-a/status", json={"status": "Feita"}, headers=AUTH)
    assert res.status_code == 503


def test_card_route_returns_the_spoken_card(tmp_path: Path) -> None:
    env = Env(tmp_path)
    res = env.client.get(f"{P}/today/card?front=go", headers=AUTH)
    assert res.status_code == 200
    assert res.json()["front"] == "go"
    assert "contapalavras" in res.json()["text"].lower()


def test_card_route_missing_front_or_plan(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.client.get(f"{P}/today/card?front=xx", headers=AUTH).status_code == 422
    assert env.client.get(f"{P}/today/card?front=corrida", headers=AUTH).status_code == 502


def test_sort_puts_untimed_first_and_keeps_ties() -> None:
    a, b, c = (
        TodayItem("10:00", "event", "a"),
        TodayItem(None, "bill", "b"),
        TodayItem("10:00", "task", "c"),
    )
    assert sort_items([a, b, c]) == [b, a, c]


async def test_a_holiday_comes_first_and_has_no_time(tmp_path: Path) -> None:
    env = Env(tmp_path)
    calendar = HolidayCalendar(InMemoryHolidays(), InMemoryState(), clock, env.log)
    await calendar.teach(DAY, "Padroeira", yearly=False)
    env.expenses.add_bill(Bill("b1", "Luz", 18690, DAY))
    env.timeline = TodayTimeline(
        env.calendar,
        env.reminders,
        env.actions,
        env.expenses,
        clock=clock,
        log=env.log,
        routine=env.routine,
        holidays=calendar,
    )
    items = env.client.get(f"{P}/today", headers=AUTH).json()["items"]
    assert items[0] == {
        "time": None,
        "kind": "holiday",
        "title": "Padroeira",
        "detail": None,
        "status": None,
        "id": None,
    }
    assert "bill" in [i["kind"] for i in items]


class BrokenHolidays(HolidayCalendar):
    async def on(self, day: date) -> None:
        raise RuntimeError("down")


@pytest.mark.parametrize(("source_down", "blocks"), [(False, []), (True, ["Bloco de Go"])])
async def test_no_block_on_a_holiday_unless_the_source_fails(
    tmp_path: Path, source_down: bool, blocks: list[str]
) -> None:
    env = Env(tmp_path)
    kind = BrokenHolidays if source_down else HolidayCalendar
    calendar = kind(InMemoryHolidays(), InMemoryState(), clock, env.log)
    await calendar.teach(DAY, "Padroeira", yearly=False)
    timeline = TodayTimeline(
        env.calendar,
        env.reminders,
        env.actions,
        env.expenses,
        clock=clock,
        log=env.log,
        alerts=(BlockAlert("go", time(18, 55), frozenset({1})),),
        holidays=calendar,
    )
    items = (await timeline.read()).items
    assert [i.title for i in items if i.kind == "alert"] == blocks


async def test_parcels_due_today_are_on_the_timeline(tmp_path: Path) -> None:
    env = Env(tmp_path)
    parcels = [
        Parcel("p1", NOW, product="Fone", status=ParcelStatus.SAIU_PARA_ENTREGA),
        Parcel("p2", NOW, status=ParcelStatus.ENVIADO, eta=DAY, store="amazon"),
        Parcel("p3", NOW, status=ParcelStatus.ENVIADO),
    ]

    async def listed() -> list[Parcel]:
        return parcels

    env.timeline = TodayTimeline(
        env.calendar,
        env.reminders,
        env.actions,
        env.expenses,
        clock=clock,
        log=env.log,
        parcels=listed,
    )
    items = env.client.get(f"{P}/today", headers=AUTH).json()["items"]
    assert [(i["kind"], i["title"], i["detail"], i["id"]) for i in items] == [
        ("parcel", "Fone", "saiu para entrega", "p1"),
        ("parcel", "Encomenda da Amazon", "enviada, previsto para 8 de dezembro", "p2"),
    ]


async def test_a_broken_parcel_list_is_only_missing(tmp_path: Path) -> None:
    env = Env(tmp_path)

    async def listed() -> list[Parcel]:
        raise ParcelStoreError("broken")

    timeline = TodayTimeline(
        env.calendar,
        env.reminders,
        env.actions,
        env.expenses,
        clock=clock,
        log=env.log,
        parcels=listed,
    )
    assert (await timeline.read()).unavailable == ["parcels"]
