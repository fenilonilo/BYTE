from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.host_status import HostStatus


class HostStatusPort(ABC):
    """Health of the machine Byte runs on, as written by a host-side timer."""

    @abstractmethod
    async def read(self) -> HostStatus:
        """Raises HostStatusUnavailableError when there is no readable snapshot."""
