from __future__ import annotations

from websockets.asyncio.server import ServerConnection, serve

from voice.main import connect_notifications

ONE_MINUTE = 24_000 * 2 * 60  # the longest notice the server sends


async def test_a_one_minute_notice_arrives_whole() -> None:
    async def send_notice(ws: ServerConnection) -> None:
        await ws.send(bytes(ONE_MINUTE))
        await ws.wait_closed()

    async with serve(send_notice, "127.0.0.1", 0) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        ws = await connect_notifications(f"ws://127.0.0.1:{port}", {})
        try:
            frame = await anext(aiter(ws))
        finally:
            await ws.close()

    assert len(frame) == ONE_MINUTE
