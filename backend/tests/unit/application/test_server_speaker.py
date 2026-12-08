from __future__ import annotations

import pytest

from app.application.server_speaker import ServerSpeaker


class Link:
    def __init__(self) -> None:
        self.sent: list[int] = []

    async def __call__(self, volume: int) -> None:
        self.sent.append(volume)


@pytest.mark.unit
async def test_set_without_a_voice_client_reports_false() -> None:
    speaker = ServerSpeaker()
    assert not await speaker.set(50)
    assert not speaker.linked
    assert speaker.volume is None


@pytest.mark.unit
async def test_set_relays_to_the_linked_client_and_its_report_wins() -> None:
    speaker, link = ServerSpeaker(), Link()
    speaker.attach(link)
    assert speaker.linked
    assert await speaker.set(70)
    assert link.sent == [70]
    assert speaker.volume == 70
    speaker.reported(69)
    assert speaker.volume == 69
    speaker.reported(150)
    assert speaker.volume == 100


@pytest.mark.unit
def test_only_the_current_link_can_detach_and_detach_forgets_the_volume() -> None:
    speaker, old, new = ServerSpeaker(), Link(), Link()
    speaker.attach(old)
    speaker.attach(new)
    speaker.reported(40)
    speaker.detach(old)
    assert speaker.linked
    assert speaker.volume == 40
    speaker.detach(new)
    assert not speaker.linked
    assert speaker.volume is None
