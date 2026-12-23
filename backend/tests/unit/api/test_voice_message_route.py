from __future__ import annotations

from collections.abc import Iterator  # noqa: TC003

import pytest

from app.api import deps
from app.application.reminder_hub import ReminderHub, ReminderListener
from app.application.status import Attention, StatusHub
from app.domain.reminders import Reminder  # noqa: TC001
from tests.fakes.logger import RecordingLogger
from tests.unit.api.test_control import AUTH, NOW, P, Panel

pytestmark = pytest.mark.unit

MIN, MAX = 14_400, 1_440_000


class Device(ReminderListener):
    async def push(self, reminder: Reminder, audio: bytes) -> None:
        pass


class House(Panel):
    def __init__(self, *, linked: bool = True) -> None:
        super().__init__()
        self.hub = ReminderHub(self.reminders, None, None, RecordingLogger())  # type: ignore[arg-type]
        if linked:
            self.hub.attach(Device())
        attention = self.attention = Attention()

        async def idle() -> None:
            return None

        status = StatusHub(idle, lambda: NOW, RecordingLogger(), attention=attention)
        overrides = self.client.app.dependency_overrides  # type: ignore[attr-defined]
        overrides[deps.get_reminder_hub] = lambda: self.hub
        overrides[deps.get_status_hub] = lambda: status
        overrides[deps.get_attention] = lambda: attention

    def record(self, body: bytes | Iterator[bytes], query: str = "") -> int:
        headers = {**AUTH, "Content-Type": "application/octet-stream"}
        self.last = self.client.post(f"{P}/speaker/message{query}", content=body, headers=headers)
        return self.last.status_code


@pytest.mark.parametrize(("size", "code"), [(MIN, 202), (MAX, 202), (MIN - 2, 422), (MIN + 1, 422)])
def test_the_size_limits(size: int, code: int) -> None:
    house = House()
    assert house.record(bytes(size)) == code
    if code == 202:
        assert house.last.json()["id"].startswith("voice-")


def test_too_long_is_refused_while_reading() -> None:
    read = 0

    def endless() -> Iterator[bytes]:
        nonlocal read
        while read < MAX * 4:
            read += 65536
            yield bytes(65536)

    assert House().record(endless()) == 413


def test_without_a_device_it_is_503() -> None:
    assert House(linked=False).record(bytes(MIN)) == 503


def test_the_sixth_waiting_is_429() -> None:
    house = House()
    assert [house.record(bytes(MIN), "?now=true") for _ in range(6)] == [202] * 5 + [429]


def test_clearing_the_attention_mark_is_a_post() -> None:
    house = House()
    house.attention.mark("lynus")
    assert house.get("/status").json()["attention"] == "lynus"
    assert house.get("/status").json()["attention"] == "lynus"
    cleared = house.send("POST", "/status/attention/clear")
    assert cleared.status_code == 200
    assert cleared.json()["attention"] is None
