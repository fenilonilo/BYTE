from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.server_status import server_report
from app.application.tool import Tool
from app.application.tools.args import object_schema
from app.domain.tools import ToolSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from app.ports.host_status import HostStatusPort


class ServerStatus(Tool):
    spec = ToolSpec(
        name="server_status",
        description="Saúde do servidor da casa: containers, disco, memória, backup e Tailscale.",
        parameters=object_schema({}),
        segment="home",
    )

    def __init__(self, port: HostStatusPort, clock: Callable[[], datetime]) -> None:
        self._port = port
        self._clock = clock

    async def execute(self, args: Mapping[str, object], key: str) -> str:
        return (await server_report(self._port, self._clock())).summary
