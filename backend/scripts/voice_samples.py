"""Hear the two voices before switching the reminders to Gemini: writes WAV files.

    python scripts/voice_samples.py            # from backend/, with Byte's own settings

The same three sentences with Piper (BYTE_PIPER_MODEL) and with Gemini (BYTE_GEMINI_API_KEY,
BYTE_GEMINI_VOICE, BYTE_GEMINI_TTS_MODEL). Gemini bills the three calls to that key.
"""

from __future__ import annotations

import asyncio
import tempfile
import wave
from pathlib import Path
from typing import TYPE_CHECKING

from app.config import load_settings
from app.domain.exceptions import SpeechError

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.config import Settings
    from app.ports.speech import SpeechPort

RATE = 24_000
SENTENCES = (
    "Lembrete: pagar a conta de luz hoje.",
    "Daqui a dez minutos começa a reunião com o time.",
    "Bom dia! Vai fazer vinte e oito graus, com chuva no fim da tarde.",
)


def piper(model: str) -> SpeechPort:
    from app.adapters.piper.piper_speech import PiperSpeech  # noqa: PLC0415 - optional extra

    return PiperSpeech(model)


def gemini(key: str, settings: Settings) -> SpeechPort:
    from google import genai  # noqa: PLC0415 - optional extra

    from app.adapters.gemini.speech import GeminiSpeech  # noqa: PLC0415 - optional extra

    client = genai.Client(api_key=key)
    return GeminiSpeech(client, settings.gemini_tts_model, settings.gemini_voice)


def failed(name: str, exc: BaseException) -> None:
    """Only the type: a vendor message may echo the request."""
    cause = exc.__cause__ if isinstance(exc, SpeechError) else None
    print(f"{name}: falhou ({type(cause or exc).__name__})")


def voices(settings: Settings) -> dict[str, SpeechPort]:
    builders: dict[str, Callable[[], SpeechPort]] = {}
    if model := settings.piper_model:
        builders["piper"] = lambda: piper(model)
    else:
        print("Sem BYTE_PIPER_MODEL: não dá para gerar a voz do Piper.")
    if settings.gemini_api_key is not None:
        key = settings.gemini_api_key.get_secret_value()
        builders["gemini"] = lambda: gemini(key, settings)
    else:
        print("Sem BYTE_GEMINI_API_KEY: não dá para gerar a voz do Gemini.")
    found: dict[str, SpeechPort] = {}
    for name, build in builders.items():
        try:
            found[name] = build()
        except Exception as exc:  # one voice that cannot load must not hide the other
            failed(name, exc)
    return found


async def main() -> None:
    folder = Path(tempfile.mkdtemp(prefix="byte-voices-"))
    for name, speech in voices(load_settings()).items():
        for number, sentence in enumerate(SENTENCES, start=1):
            try:
                pcm = await asyncio.wait_for(speech.synthesize(sentence), 60)
            except Exception as exc:
                failed(name, exc)
                break
            path = folder / f"{name}-{number}.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(RATE)
                wav.writeframes(pcm)
            print(path)


if __name__ == "__main__":
    asyncio.run(main())
