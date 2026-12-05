"""Render a document's index.html to an A4 PDF with Playwright's Chromium, network blocked.

Usage: render_pdf.py <index.html> <documento.pdf>. Runs on the host from the venv that
install-docs-worker.sh creates; it is not part of the backend. Exits non-zero on failure.
"""

import sys
from pathlib import Path

from playwright.sync_api import Route, sync_playwright


def main(html: str, pdf: str) -> None:
    doc = Path(html).resolve()
    # Only the document's own folder: no network, and no file:// read of byte-docs' home.
    folder = doc.parent.as_uri() + "/"

    def only_local(route: Route) -> None:
        if route.request.url.startswith(folder):
            route.continue_()
        else:
            route.abort()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.route("**/*", only_local)
            page.goto(doc.as_uri(), wait_until="load", timeout=60_000)
            page.pdf(path=pdf, format="A4", print_background=True)
        finally:
            browser.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: render_pdf.py <index.html> <documento.pdf>")
    main(sys.argv[1], sys.argv[2])
