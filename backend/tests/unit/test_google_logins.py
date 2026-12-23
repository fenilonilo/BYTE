"""The two one-time login scripts; no request leaves this machine, nothing is written."""

from __future__ import annotations

import importlib
import io
import sys
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

SCRIPTS = str(Path(__file__).parents[2] / "scripts")


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """Loads a script and answers its paste-mode flow with a made-up code and token."""
    monkeypatch.syspath_prepend(SCRIPTS)
    monkeypatch.chdir(tmp_path)
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BYTE_GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("BYTE_GOOGLE_CLIENT_SECRET", "cs")
    printed: list[str] = []
    saved: list[dict[str, str]] = []

    def say(*args: object, **_: object) -> None:
        printed.append(" ".join(map(str, args)))

    def paste(_: str) -> str:
        url = next(line for line in printed if "accounts.google.com" in line).split()[-1]
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]
        return f"http://127.0.0.1:1/?state={state}&code=c"

    monkeypatch.setattr("builtins.print", say)
    monkeypatch.setattr("builtins.input", paste)

    def exchange(request: object) -> io.BytesIO:
        return io.BytesIO(b'{"refresh_token": "tok-123"}')

    monkeypatch.setattr("urllib.request.urlopen", exchange)
    monkeypatch.setattr(sys, "argv", ["x"])

    def run(name: str) -> tuple[str, list[dict[str, str]]]:
        for module in ("google_login", "gmail_login"):
            monkeypatch.delitem(sys.modules, module, raising=False)
        monkeypatch.setattr(importlib.import_module("google_login"), "_save", saved.append)
        importlib.import_module(name).main()
        return "\n".join(printed), saved

    return run


def _scope(said: str) -> list[str]:
    url = next(line for line in said.splitlines() if "accounts.google.com" in line).split()[-1]
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["scope"]


def test_the_calendar_login_still_saves_and_prints_no_token(script: Any) -> None:
    said, saved = script("google_login")
    assert saved[0]["BYTE_GOOGLE_REFRESH_TOKEN"] == "tok-123"
    assert "calendar.events" in _scope(said)[0]
    assert "tok-123" not in said


def test_the_gmail_login_asks_to_read_only_and_saves_nothing(script: Any) -> None:
    said, saved = script("gmail_login")
    assert _scope(said) == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert said.count("BYTE_GMAIL_REFRESH_TOKEN=tok-123") == 1
    assert saved == []
