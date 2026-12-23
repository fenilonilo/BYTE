"""Page where the owner says which recorded wakes were really them.

python -m voice.review [--port 8099] [--host-name NAME]

Loopback only. It plays private audio of the home: the Host, Origin and X-Byte checks keep other
web pages the owner visits from reading or labelling it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, cast, get_args
from urllib.parse import unquote

from voice.config import ClipSettings
from voice.labels import Label, LabelStore, list_clips

if TYPE_CHECKING:
    from collections.abc import Mapping
    from socket import socket

PAGE = Path(__file__).with_name("review.html")
MAX_BODY = 4096
_HOST = re.compile(r"([^:@/]+)(?::\d+)?")


class ReviewHandler(BaseHTTPRequestHandler):
    timeout = 10

    def __init__(
        self,
        request: socket,
        address: tuple[str, int],
        server: ThreadingHTTPServer,
        *,
        clips: Path,
        labels: LabelStore,
        hosts: frozenset[str],
    ) -> None:
        self._clips = clips
        self._labels = labels
        self._hosts = hosts
        super().__init__(request, address, server)  # serves the request

    def end_headers(self) -> None:
        # here so that error answers carry them too
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        if not self._host_allowed():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        path = self.path.partition("?")[0]
        try:
            if path == "/":
                self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/clips":
                self._send_clip_list()
            elif path.startswith("/clips/") and (
                name := unquote(path.removeprefix("/clips/"))
            ) in list_clips(self._clips):
                self._send_audio((self._clips / name).read_bytes())
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except FileNotFoundError:  # rotated away since it was listed
            self.send_error(HTTPStatus.NOT_FOUND)
        except (OSError, ValueError):
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        length = self.headers.get("Content-Length", "")
        size = int(length) if length.isdecimal() else -1
        # read before refusing: closing on unread bytes can reset the connection
        body = self.rfile.read(min(max(size, 0), 16 * MAX_BODY))
        refused = self._refusal(size)
        if refused is not None:
            self.send_error(refused)
            return
        try:
            data = json.loads(body)
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        self._save_label(data)

    def _refusal(self, size: int) -> HTTPStatus | None:
        origin = self.headers.get("Origin")
        if not self._host_allowed() or (origin is not None and not self._origin_allowed(origin)):
            return HTTPStatus.FORBIDDEN
        if self.path != "/api/label":
            return HTTPStatus.NOT_FOUND
        if self.headers.get("X-Byte") != "1":
            return HTTPStatus.FORBIDDEN
        if self.headers.get_content_type() != "application/json":
            return HTTPStatus.UNSUPPORTED_MEDIA_TYPE
        return None if 0 <= size <= MAX_BODY else HTTPStatus.BAD_REQUEST

    def _save_label(self, data: object) -> None:
        fields = cast("Mapping[str, object]", data if isinstance(data, dict) else {})
        label = fields.get("label")
        if "label" not in fields or label not in (None, *get_args(Label)):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        name = fields.get("name")
        try:
            if name not in list_clips(self._clips):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._labels.set(cast("str", name), cast("Label | None", label))
        except (OSError, ValueError):
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self._send(b"{}", "application/json")

    def _host_allowed(self) -> bool:
        hosts = self.headers.get_all("Host", [])
        return len(hosts) == 1 and self._is_ours(hosts[0])

    def _origin_allowed(self, origin: str) -> bool:
        scheme, _, host = origin.partition("://")
        return scheme in ("http", "https") and self._is_ours(host)

    def _is_ours(self, host: str) -> bool:
        match = _HOST.fullmatch(host)
        return match is not None and match[1].lower() in self._hosts

    def _send_clip_list(self) -> None:
        labels = self._labels.all()
        clips = [{"name": name, "label": labels.get(name)} for name in list_clips(self._clips)]
        self._send(json.dumps(clips).encode(), "application/json")

    def _send_audio(self, audio: bytes) -> None:
        # iOS Safari only plays media from a server that answers ranges
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match is None or not any(match.groups()):
            self._send(audio, "audio/wav")
            return
        size = len(audio)
        first, last = match.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(int(last), size - 1) if first and last else size - 1
        if start > end:
            self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
            return
        self._send(audio[start : end + 1], "audio/wav", f"bytes {start}-{end}/{size}")

    def _send(self, body: bytes, content_type: str, span: str | None = None) -> None:
        self.send_response(HTTPStatus.OK if span is None else HTTPStatus.PARTIAL_CONTENT)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        if span is not None:
            self.send_header("Content-Range", span)
        self.end_headers()
        self.wfile.write(body)


def make_server(clips: Path, port: int, host_name: str | None) -> ThreadingHTTPServer:
    hosts = frozenset({"localhost", "127.0.0.1"} | ({host_name.lower()} if host_name else set()))
    labels = LabelStore(clips / "labels.json")

    def handler(
        request: socket, address: tuple[str, int], server: ThreadingHTTPServer
    ) -> ReviewHandler:
        return ReviewHandler(request, address, server, clips=clips, labels=labels, hosts=hosts)

    return ThreadingHTTPServer(("127.0.0.1", port), handler)  # pyright: ignore[reportArgumentType]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m voice.review")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--host-name", help="the tailnet name used by tailscale serve")
    args = parser.parse_args(argv)
    clips = ClipSettings().clip_dir
    if not clips.is_dir():
        sys.exit(f"A pasta de gravações não existe: {clips}")
    with make_server(clips, cast("int", args.port), cast("str | None", args.host_name)) as server:
        sys.stdout.write(f"Abra http://127.0.0.1:{server.server_address[1]} (Ctrl+C encerra).\n")
        sys.stdout.flush()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            sys.stdout.write("Encerrado.\n")


if __name__ == "__main__":
    main()
