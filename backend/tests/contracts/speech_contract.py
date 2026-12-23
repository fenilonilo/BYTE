from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.ports.speech import SpeechPort


class SpeechContract(ABC):
    """Every SpeechPort adapter must pass this."""

    @abstractmethod
    def make(self) -> SpeechPort: ...

    async def test_speaks_whole_pcm16_samples(self) -> None:
        assert len(await self.make().synthesize("pagar a luz")) % 2 == 0

    async def test_the_same_text_can_be_asked_again(self) -> None:
        speech = self.make()
        first = await speech.synthesize("pagar a luz")
        assert await speech.synthesize("pagar a luz") == first
