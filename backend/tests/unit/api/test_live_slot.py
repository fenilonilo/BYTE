from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from starlette.websockets import WebSocketDisconnect

from app.api.live_slot import LiveSlot

if TYPE_CHECKING:
    from fastapi import WebSocket


class VanishedSocket:
    """A client that dropped without a close frame: Starlette raises 1006 on send."""

    def __init__(self) -> None:
        self.close_attempts = 0

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        self.close_attempts += 1
        raise WebSocketDisconnect(code=1006)


@pytest.mark.unit
async def test_a_vanished_previous_client_does_not_fail_the_new_claim() -> None:
    slot = LiveSlot()
    gone, fresh = VanishedSocket(), VanishedSocket()
    await slot.claim(cast("WebSocket", gone))

    await slot.claim(cast("WebSocket", fresh))

    assert gone.close_attempts == 1
    slot.release(cast("WebSocket", fresh))
    await slot.claim(cast("WebSocket", VanishedSocket()))  # slot is free again, no close attempted
    assert fresh.close_attempts == 0


@pytest.mark.unit
async def test_busy_while_a_socket_holds_the_slot() -> None:
    slot = LiveSlot()
    socket = cast("WebSocket", object())
    assert not slot.busy
    await slot.claim(socket)
    assert slot.busy
    slot.release(socket)
    assert not slot.busy
