from __future__ import annotations

import asyncio

import pytest

from app.application.owner_filter import OwnerFilter, OwnerOutcome
from app.application.tools.voice import SetOwnerFilter
from app.domain.exceptions import ToolArgumentError


class Link:
    """The voice client: answers a request with what `reply` says it now holds."""

    def __init__(self, owner: OwnerFilter, *reply: tuple[bool, bool]) -> None:
        self.owner = owner
        self.reply = reply
        self.sent: list[bool] = []

    async def __call__(self, on: bool) -> None:
        self.sent.append(on)
        for held, ready in self.reply:
            self.owner.reported(held, ready)


def linked(*reply: tuple[bool, bool]) -> tuple[OwnerFilter, Link]:
    owner = OwnerFilter(timeout=0.01)
    link = Link(owner, *reply)
    owner.attach(link)
    return owner, link


@pytest.mark.unit
async def test_without_a_voice_client_nothing_is_claimed() -> None:
    owner = OwnerFilter()
    assert await owner.set(True) is OwnerOutcome.OFFLINE
    assert (owner.linked, owner.on, owner.ready) == (False, False, False)


@pytest.mark.unit
@pytest.mark.parametrize("on", [True, False])
async def test_the_change_counts_only_once_the_client_reports_it(on: bool) -> None:
    owner, link = linked((on, True))
    assert await owner.set(on) is OwnerOutcome.DONE
    assert link.sent == [on]
    assert (owner.on, owner.ready) == (on, True)


@pytest.mark.unit
async def test_a_client_without_a_model_refuses_to_turn_on() -> None:
    owner, _ = linked((False, False))
    assert await owner.set(True) is OwnerOutcome.NOT_TRAINED
    assert not owner.on


@pytest.mark.unit
async def test_a_silent_client_leaves_the_state_unknown() -> None:
    owner, _ = linked()
    assert await owner.set(True) is OwnerOutcome.UNKNOWN
    assert (owner.on, owner.ready) == (False, False)


@pytest.mark.unit
async def test_a_report_that_crossed_the_request_is_not_taken_as_the_answer() -> None:
    owner, _ = linked((False, True), (True, True))
    assert await owner.set(True) is OwnerOutcome.DONE


@pytest.mark.unit
async def test_the_answer_may_arrive_after_the_request_was_sent() -> None:
    owner = OwnerFilter(timeout=1)

    async def send(on: bool) -> None:
        asyncio.get_running_loop().call_soon(owner.reported, on, True)

    owner.attach(send)
    assert await owner.set(True) is OwnerOutcome.DONE


@pytest.mark.unit
async def test_losing_the_link_forgets_the_state_and_only_the_current_link_detaches() -> None:
    owner, old = linked()
    new = Link(owner)
    owner.attach(new)
    owner.reported(True, True)
    owner.detach(old)
    assert (owner.linked, owner.on) == (True, True)
    owner.detach(new)
    assert (owner.linked, owner.on, owner.ready) == (False, False, False)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("reply", "text"),
    [
        (((True, True),), "Pronto, agora só você me chama por voz."),
        (((False, False),), "Ainda não treinei com a sua voz."),
        ((), "Estado desconhecido: o aparelho de voz não confirmou."),
    ],
)
async def test_the_tool_says_what_happened(reply: tuple[tuple[bool, bool], ...], text: str) -> None:
    owner, _ = linked(*reply)
    assert await SetOwnerFilter(owner).execute({"on": True}, "k") == text


@pytest.mark.unit
async def test_the_tool_turns_it_off_and_reports_a_missing_voice_client() -> None:
    owner, _ = linked((False, True))
    off = await SetOwnerFilter(owner).execute({"on": False}, "k")
    assert off == "Pronto, qualquer pessoa pode me chamar por voz."
    gone = await SetOwnerFilter(OwnerFilter()).execute({"on": True}, "k")
    assert gone == "O aparelho de voz está desligado."


@pytest.mark.unit
@pytest.mark.parametrize("args", [{}, {"on": "false"}, {"on": 1}, {"on": None}])
async def test_the_tool_never_guesses_the_switch(args: dict[str, object]) -> None:
    with pytest.raises(ToolArgumentError):
        await SetOwnerFilter(OwnerFilter()).execute(args, "k")


@pytest.mark.unit
def test_the_tool_needs_no_confirmation_and_lives_in_the_home_segment() -> None:
    spec = SetOwnerFilter(OwnerFilter()).spec
    assert (spec.name, spec.segment) == ("set_owner_filter", "home")
    assert not spec.requires_confirmation
