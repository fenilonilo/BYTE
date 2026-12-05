from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import HostStatusUnavailableError
from app.ports.host_status import HostStatusPort

if TYPE_CHECKING:
    from app.domain.host_status import HostStatus


class InMemoryHostStatus(HostStatusPort):
    def __init__(self, status: HostStatus | None = None) -> None:
        self.status = status

    async def read(self) -> HostStatus:
        if self.status is None:
            raise HostStatusUnavailableError("no snapshot")
        return self.status
