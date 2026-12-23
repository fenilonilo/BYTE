from __future__ import annotations

import pytest

from app.application.tools.phone import FindPhone
from app.domain.fast_path import match
from tests.fakes.push import RecordingPush

pytestmark = pytest.mark.unit


async def test_it_sends_an_urgent_ring_and_promises_only_the_alert() -> None:
    push = RecordingPush()
    reply = await FindPhone(push).execute({}, "k")
    assert push.sent == [("Byte", "Procurando o celular.", "urgent")]
    assert push.links == ["ring"]
    assert reply == "Mandei o alerta para o celular."
    assert FindPhone.spec.segment == "home"


async def test_it_says_when_no_phone_got_it() -> None:
    reply = await FindPhone(RecordingPush(ok=False)).execute({}, "k")
    assert "cadastrado" in reply


@pytest.mark.parametrize(
    "said", ["Cadê meu celular?", "acha meu celular", "Byte, cadê o meu celular"]
)
def test_the_fast_path_knows_it(said: str) -> None:
    command = match(said)
    assert command is not None
    assert (command.tool, command.args, command.reply) == ("find_phone", {}, None)
