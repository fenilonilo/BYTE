from __future__ import annotations

import http.client
import json
import threading
from typing import TYPE_CHECKING

import pytest

from voice import review
from voice.labels import LabelStore

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

WAKE = "20261119T180005Z_0.96.wav"
NEAR = "near/20261120T180005Z_0.55.wav"
AUDIO = b"RIFF0123456789"
HOST = "server.example.ts.net"
JSON = {"Content-Type": "application/json", "X-Byte": "1"}


@pytest.fixture
def clips(tmp_path: Path) -> Path:
    root = tmp_path / "clips"
    for name in (WAKE, NEAR, "command/20261121T180005Z_0.00.wav"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(AUDIO)
    (tmp_path / "outside.wav").write_bytes(AUDIO)
    return root


@pytest.fixture
def port(clips: Path) -> Iterator[int]:
    server = review.make_server(clips, 0, HOST)
    assert server.server_address[0] == "127.0.0.1"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()
    thread.join()


def call(
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[http.client.HTTPResponse, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, body, dict(headers or {}))
        response = connection.getresponse()
        return response, response.read()
    finally:
        connection.close()


def label(port: int, name: object, value: object, headers: Mapping[str, str] = JSON) -> int:
    body = json.dumps({"name": name, "label": value}).encode()
    return call(port, "POST", "/api/label", body, headers)[0].status


def test_the_page_is_served_with_its_guards(port: int) -> None:
    response, body = call(port, "GET", "/")
    assert response.status == 200
    assert response.headers["Content-Type"] == "text/html; charset=utf-8"
    assert response.headers["Content-Security-Policy"] == "default-src 'self' 'unsafe-inline'"
    assert response.headers["Cache-Control"] == "no-store"
    page = body.decode()
    assert 'lang="pt-BR"' in page
    assert "http://" not in page
    assert "https://" not in page


def test_clips_are_listed_newest_first_with_their_label(port: int, clips: Path) -> None:
    LabelStore(clips / "labels.json").set(WAKE, "eu")
    response, body = call(port, "GET", "/api/clips")
    assert response.headers["Cache-Control"] == "no-store"
    assert json.loads(body) == [{"name": NEAR, "label": None}, {"name": WAKE, "label": "eu"}]


@pytest.mark.parametrize("name", [WAKE, NEAR])
def test_a_listed_clip_is_played(port: int, name: str) -> None:
    response, body = call(port, "GET", f"/clips/{name}")
    assert (response.status, body) == (200, AUDIO)
    assert response.headers["Content-Type"] == "audio/wav"
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("asked", "status", "part"),
    [
        ("bytes=0-3", 206, AUDIO[:4]),
        ("bytes=4-", 206, AUDIO[4:]),
        ("bytes=-3", 206, AUDIO[-3:]),
        ("bytes=10-999", 206, AUDIO[10:]),
        ("bytes=99-", 416, b""),
        ("items=1", 200, AUDIO),
    ],
)
def test_a_part_of_a_clip_can_be_asked(port: int, asked: str, status: int, part: bytes) -> None:
    response, body = call(port, "GET", f"/clips/{WAKE}", headers={"Range": asked})
    assert response.status == status
    assert status == 416 or body == part


@pytest.mark.parametrize(
    "path",
    [
        "/clips/../outside.wav",
        "/clips/%2e%2e/outside.wav",
        "/clips/%2e%2e%2foutside.wav",
        "/clips/near/../../outside.wav",
        "/clips//etc/passwd",
        "/clips/labels.json",
        "/clips/command/20261121T180005Z_0.00.wav",
        "/clips/%00",
        "/clips/",
        "/review.py",
    ],
)
def test_nothing_but_a_listed_clip_is_served(port: int, clips: Path, path: str) -> None:
    LabelStore(clips / "labels.json").set(WAKE, "eu")
    response, body = call(port, "GET", path)
    assert response.status == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert AUDIO not in body


@pytest.mark.parametrize(
    "host", ["localhost", "127.0.0.1:8099", HOST, f"{HOST}:8445", HOST.upper()]
)
def test_the_allowed_hosts(port: int, host: str) -> None:
    assert call(port, "GET", "/api/clips", headers={"Host": host})[0].status == 200


@pytest.mark.parametrize(
    "host",
    ["evil.example", f"{HOST}.evil.example", "localhost.evil", "evil@localhost", "localhost:x", ""],
)
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/"), ("GET", "/api/clips"), ("GET", f"/clips/{WAKE}"), ("POST", "/api/label")],
)
def test_other_hosts_are_refused(port: int, host: str, method: str, path: str) -> None:
    body = json.dumps({"name": WAKE, "label": "eu"}).encode() if method == "POST" else None
    response, answer = call(port, method, path, body, {"Host": host, **JSON})
    assert response.status == 403
    assert response.headers["Cache-Control"] == "no-store"
    assert AUDIO not in answer


def test_a_label_is_saved_and_can_be_undone(port: int, clips: Path) -> None:
    store = LabelStore(clips / "labels.json")
    assert label(port, NEAR, "nao") == 200
    assert store.all() == {NEAR: "nao"}
    assert label(port, NEAR, None) == 200
    assert store.all() == {}


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Content-Type": "application/json"}, 403),
        ({**JSON, "X-Byte": "0"}, 403),
        ({"X-Byte": "1"}, 415),
        ({**JSON, "Content-Type": "text/plain"}, 415),
        ({**JSON, "Origin": "https://evil.example"}, 403),
        ({**JSON, "Origin": "null"}, 403),
        ({**JSON, "Origin": f"https://{HOST}:8445"}, 200),
        ({**JSON, "Origin": "http://localhost:8099"}, 200),
    ],
)
def test_who_may_label(port: int, clips: Path, headers: dict[str, str], status: int) -> None:
    assert label(port, WAKE, "eu", headers) == status
    assert bool(LabelStore(clips / "labels.json").all()) == (status == 200)


@pytest.mark.parametrize(
    ("name", "value", "status"),
    [
        ("../outside.wav", "eu", 404),
        ("command/20261121T180005Z_0.00.wav", "eu", 404),
        (1, "eu", 404),
        (WAKE, "talvez", 400),
        (WAKE, ["eu"], 400),
    ],
)
def test_bad_labels_are_refused(
    port: int, clips: Path, name: object, value: object, status: int
) -> None:
    assert label(port, name, value) == status
    assert LabelStore(clips / "labels.json").all() == {}


@pytest.mark.parametrize("body", [b"", b"[1]", b"{broken", b"x" * 5000])
def test_bad_bodies_are_refused(port: int, body: bytes) -> None:
    assert call(port, "POST", "/api/label", body, JSON)[0].status == 400


@pytest.mark.parametrize(("method", "status"), [("PUT", 501), ("POST", 404)])
def test_other_methods_and_paths_are_not_cached_either(port: int, method: str, status: int) -> None:
    response, _ = call(port, method, "/", b"{}", JSON)
    assert response.status == status
    assert response.headers["Cache-Control"] == "no-store"


def test_a_damaged_label_file_answers_an_error(port: int, clips: Path) -> None:
    (clips / "labels.json").write_text("{broken")
    assert call(port, "GET", "/api/clips")[0].status == 500
    assert label(port, WAKE, "eu") == 500
    assert (clips / "labels.json").read_text() == "{broken"


def test_the_cli_serves_until_stopped(
    clips: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def stop(_server: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(review.ThreadingHTTPServer, "serve_forever", stop)
    monkeypatch.setenv("BYTE_VOICE_CLIP_DIR", str(clips))
    monkeypatch.chdir(clips)  # no settings file in reach
    review.main(["--port", "0", "--host-name", HOST])
    assert "127.0.0.1" in capsys.readouterr().out


def test_the_cli_needs_the_clip_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BYTE_VOICE_CLIP_DIR", str(tmp_path / "none"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="não existe"):
        review.main([])
