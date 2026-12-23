"""The real SDK against a server on this machine: nobody calls Google."""

from __future__ import annotations

import base64
import io
import json
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, cast

import pytest
from google import genai
from google.genai import types

from app.adapters.gemini.speech import GeminiSpeech
from app.domain.exceptions import SpeechError
from tests.contracts.speech_contract import SpeechContract

if TYPE_CHECKING:
    from collections.abc import Iterator

    from app.ports.speech import SpeechPort

pytestmark = pytest.mark.unit


def wav(pcm: bytes, rate: int = 24_000, channels: int = 1, width: int = 2) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(width)
        file.setframerate(rate)
        file.writeframes(pcm)
    return out.getvalue()


class Google(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.status = 200
        self.audio: bytes | None = wav(b"ab" * 100)
        self.asked: list[tuple[str, dict[str, Any]]] = []


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        google = cast("Google", self.server)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        google.asked.append((self.path, json.loads(body)))
        content: list[dict[str, str]] = []
        if google.audio is not None:
            data = base64.b64encode(google.audio).decode()
            content.append({"type": "audio", "data": data, "mime_type": "audio/wav"})
        answer = json.dumps(
            {
                "id": "i",
                "status": "completed",
                "steps": [{"type": "model_output", "content": content}],
            }
        ).encode()
        self.send_response(google.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.send_header("x-should-retry", "false")
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def google() -> Iterator[Google]:
    server = Google()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def speech_for(server: Google) -> GeminiSpeech:
    url = f"http://127.0.0.1:{server.server_port}"
    client = genai.Client(api_key="test", http_options=types.HttpOptions(base_url=url))
    return GeminiSpeech(client, "gemini-3.8-flash-lite-tts", "Charon")


class TestGeminiContract(SpeechContract):
    @pytest.fixture(autouse=True)
    def _server(self, google: Google) -> None:
        self.google = google

    def make(self) -> SpeechPort:
        return speech_for(self.google)


async def test_asks_as_documented_and_returns_the_pcm(google: Google) -> None:
    assert await speech_for(google).synthesize("pagar a luz") == b"ab" * 100
    ((path, body),) = google.asked
    assert path == "/v1beta/interactions"
    assert body == {
        "model": "gemini-3.8-flash-lite-tts",
        "input": "pagar a luz",
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": "Charon"}]},
        "store": False,
    }


@pytest.mark.parametrize(
    "audio",
    [
        None,
        b"not a wav",
        wav(b""),
        wav(b"ab", rate=22_050),
        wav(b"abab", channels=2),
        wav(b"ab", width=1),
    ],
)
async def test_an_unusable_answer_is_a_speech_error(google: Google, audio: bytes | None) -> None:
    google.audio = audio
    with pytest.raises(SpeechError):
        await speech_for(google).synthesize("oi")


async def test_a_refused_call_is_a_speech_error(google: Google) -> None:
    google.status = 400
    with pytest.raises(SpeechError):
        await speech_for(google).synthesize("oi")
