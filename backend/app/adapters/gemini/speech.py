from __future__ import annotations

import base64
import io
import wave
from typing import TYPE_CHECKING, cast

from app.domain.exceptions import SpeechError
from app.ports.speech import SpeechPort

if TYPE_CHECKING:
    from google import genai
    from google.genai.interactions import Interaction

RATE = 24_000  # the live audio contract


class GeminiSpeech(SpeechPort):
    """Gemini TTS through the Interactions API, in the voice of the live conversation."""

    def __init__(self, client: genai.Client, model: str, voice: str) -> None:
        # the client is kept: collected, it closes the connections `interactions` still uses.
        # `interactions` is read here: the first access imports the module, blocking the loop
        self._client = client
        self._interactions = client.aio.interactions
        self._model = model
        self._voice = voice

    async def synthesize(self, text: str) -> bytes:
        try:
            created = await self._interactions.create(
                api_version="v1beta",
                model=self._model,
                input=text,
                response_format={"type": "audio"},
                generation_config={"speech_config": [{"voice": self._voice}]},
                store=False,  # Google keeps interactions by default; these are the owner's
            )
            answer = cast("Interaction", created)  # not streamed, which the SDK types cannot tell
            audio = answer.output_audio
            if audio is None or audio.data is None:
                raise SpeechError("gemini answered without audio")
            return _pcm(base64.b64decode(audio.data))
        except Exception as exc:  # the SDK has its own error tree; any failure means no voice
            raise SpeechError("gemini synthesis failed") from exc


def _pcm(data: bytes) -> bytes:
    with wave.open(io.BytesIO(data), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise SpeechError("gemini audio is not PCM16 mono 24 kHz")
        pcm = wav.readframes(wav.getnframes())
    if not pcm:
        raise SpeechError("gemini audio is empty")
    return pcm
