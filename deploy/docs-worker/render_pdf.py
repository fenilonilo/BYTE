"""Render a document's index.html to an A4 PDF with Playwright's Chromium, offline.

Usage: render_pdf.py <index.html> <documento.pdf>. Runs on the host from the venv that
install-docs-worker.sh creates; it is not part of the backend. Exits non-zero on failure.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(html: str, pdf: str) -> None:
    # set_content, not a file:// URL: an about:blank page cannot load file:// subresources,
    # so nothing in byte-docs' home or other documents can be pulled into the PDF.
    content = Path(html).read_text(encoding="utf-8")

    with sync_playwright() as p:
        # page.route misses WebSocket and WebRTC: a dead proxy (loopback included) and no
        # unproxied UDP cut those too, and every WebSocket is closed before it connects.
        browser = p.chromium.launch(
            proxy={"server": "http://127.0.0.1:9"},
            args=[
                "--proxy-bypass-list=<-loopback>",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ],
        )
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.route_web_socket("**/*", lambda ws: ws.close())
            page.set_content(content, wait_until="load", timeout=60_000)
            page.pdf(path=pdf, format="A4", print_background=True)
        finally:
            browser.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: render_pdf.py <index.html> <documento.pdf>")
    main(sys.argv[1], sys.argv[2])
