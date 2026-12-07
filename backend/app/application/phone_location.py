from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.weather import PhoneFix


class PhoneLocation:
    """Where the owner's phone last said it was. The Byte app reports it while it is open."""

    # shortcut: memory only, lost on restart; the app reports again the next time it opens
    def __init__(self) -> None:
        self.last: PhoneFix | None = None
