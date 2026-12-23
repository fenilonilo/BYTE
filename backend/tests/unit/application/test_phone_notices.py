from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.files.json_parcels import JsonParcelStore
from app.adapters.files.json_reminder_store import JsonReminderStore
from app.adapters.files.json_state import JsonState
from app.application.parcels import ParcelService
from app.application.phone_notices import PhoneNotices
from app.domain.exceptions import ParcelStoreError, StateError
from app.domain.parcels import ParcelStatus as S, Sighting
from tests.fakes.logger import RecordingLogger

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)


class Env:
    def __init__(self, tmp_path: Path, state: JsonState | None = None) -> None:
        self.now = NOW
        self.log = RecordingLogger()
        self.file = tmp_path / "parcels.json"
        self.reminders = JsonReminderStore(tmp_path / "r.json")
        self.service = ParcelService(
            JsonParcelStore(self.file), (), self.reminders, lambda: self.now, self.log
        )
        self.state = state or JsonState(tmp_path / "state")
        self.notices = PhoneNotices(self.service, self.state, lambda: self.now, self.log)

    async def order(self, number: str, product: str) -> None:
        await self.service.record(
            [Sighting("gmail", S.ENVIADO, NOW, store="amazon", order=number, product=product)]
        )

    async def send(self, title: str, text: str = "", after: timedelta = timedelta()) -> None:
        self.now = NOW + after
        await self.notices.take("amazon", title, text, self.now)

    async def statuses(self) -> dict[str, S]:
        return {p.product: p.status for p in await self.service.visible()}


async def test_the_same_notice_posted_again_changes_and_says_nothing(tmp_path: Path) -> None:
    env = Env(tmp_path)
    await env.order("1", "Cafeteira")
    await env.send("Seu pedido foi entregue")
    await env.order("2", "Teclado")
    said = await env.reminders.all()
    assert len(said) == 1
    # the only parcel still to come is now the other one: it must not take the repeat
    await env.send("Seu pedido foi entregue", after=timedelta(minutes=3))
    assert await env.statuses() == {"Cafeteira": S.ENTREGUE, "Teclado": S.ENVIADO}
    assert await env.reminders.all() == said


async def test_news_without_a_number_never_makes_a_parcel(tmp_path: Path) -> None:
    env = Env(tmp_path)
    await env.send("Seu pedido saiu para entrega")
    assert await env.service.visible() == ()
    assert await env.notices.status(env.now) == (NOW, 1)
    await env.send("Seu pedido saiu para entrega", after=timedelta(minutes=1))
    assert (await env.notices.status(env.now))[1] == 1  # a repeat is not counted again


async def test_unread_notices_are_counted_for_30_days_and_kept_as_times(tmp_path: Path) -> None:
    env = Env(tmp_path)
    await env.send("SEGREDO", "SEGREDO")
    await env.send("Promoção", after=timedelta(days=29))
    assert (await env.notices.status(env.now))[1] == 2
    assert (await env.notices.status(NOW + timedelta(days=30)))[1] == 1
    assert "SEGREDO" not in (tmp_path / "state" / "phone_notices.json").read_text()
    assert "SEGREDO" not in str(env.log.__dict__)


async def test_what_was_counted_survives_a_restart(tmp_path: Path) -> None:
    env = Env(tmp_path)
    await env.send("Promoção")
    again = Env(tmp_path)
    assert await again.notices.status(NOW) == (NOW, 1)
    state = await again.notices.source()
    assert state is not None
    assert (state.name, state.ok, state.checked_at) == ("notificacao", True, NOW)


class Broken(JsonState):
    async def read(self, key: str) -> dict[str, object]:
        raise StateError("no")

    async def write(self, key: str, value: Mapping[str, object]) -> None:
        raise StateError("no")


async def test_a_state_that_fails_does_not_lose_the_news(tmp_path: Path) -> None:
    env = Env(tmp_path, Broken(tmp_path))
    assert await env.notices.source() is None
    await env.send("Pedido enviado", "Pedido 701-1234567-1234567")
    assert len(await env.service.visible()) == 1
    assert await env.notices.source() is not None


async def test_news_that_could_not_be_stored_may_be_sent_again(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.file.write_text("{", encoding="utf-8")
    with pytest.raises(ParcelStoreError):
        await env.send("Pedido enviado", "Pedido 701-1234567-1234567")
    env.file.unlink()
    await env.send("Pedido enviado", "Pedido 701-1234567-1234567")
    assert len(await env.service.visible()) == 1
