from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import TextContent

from app.domain.exceptions import FinanceError

if TYPE_CHECKING:
    from mcp.types import CallToolResult

DEFAULT_TIMEOUT = 8.0


class FinFlowClient:
    """Calls FinFlow's MCP tools. One short session per call: the traffic is a handful of
    requests a day, and nothing stays open to go stale while FinFlow restarts."""

    def __init__(self, url: str, token: str, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}
        self._timeout = timeout

    async def call(self, tool: str, args: dict[str, object]) -> object:
        try:
            async with asyncio.timeout(self._timeout):
                return parse_result(await self._call(tool, args))
        except FinanceError:
            raise
        except Exception as exc:  # transport, protocol and timeout errors all look alike here
            raise FinanceError(f"finflow {type(exc).__name__}") from exc

    async def _call(self, tool: str, args: dict[str, object]) -> CallToolResult:
        http = create_mcp_http_client(self._headers, httpx.Timeout(self._timeout))
        async with (
            http,
            streamable_http_client(self._url, http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            return await session.call_tool(tool, args)


def parse_result(result: CallToolResult) -> object:
    texts = [b.text for b in result.content if isinstance(b, TextContent)]
    if result.isError:
        # FinFlow's tool errors are written for the model (e.g. "Categoria 'x' não encontrada...")
        raise FinanceError(" ".join(texts) or "finflow recusou o pedido")
    structured = result.structuredContent
    if structured is not None:
        return structured.get("result", structured) if len(structured) == 1 else structured
    try:
        values = [json.loads(t) for t in texts]
    except ValueError as exc:
        raise FinanceError("resposta ilegível do finflow") from exc
    # shortcut: older servers send a list result as one text block per item, so a one-item list
    # is read as that item; structuredContent (current servers) has no such ambiguity
    return values[0] if len(values) == 1 else values
