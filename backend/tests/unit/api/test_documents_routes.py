from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.memory.in_memory_documents import InMemoryDocuments
from app.api import deps
from app.api.documents import READER, for_viewer, router
from app.domain.documents import DocumentJob, DocumentStatus
from app.domain.exceptions import DocumentError
from tests.fakes.world import TOKEN, make_settings

pytestmark = pytest.mark.unit

AUTH = {"Authorization": f"Bearer {TOKEN}"}
P = "/api/v1/documents"
OLD, NEW, BUSY = "a" * 12, "b" * 12, "c" * 12


class BrokenDocuments(InMemoryDocuments):
    async def all(self):  # type: ignore[no-untyped-def,override]
        raise DocumentError("disk")

    async def file(self, doc_id, name):  # type: ignore[no-untyped-def,override]
        raise DocumentError("disk")

    async def delete(self, doc_id):  # type: ignore[no-untyped-def,override]
        raise DocumentError("disk")


async def seeded() -> InMemoryDocuments:
    store = InMemoryDocuments()
    for i, doc_id in enumerate((OLD, NEW, BUSY)):
        await store.submit(
            DocumentJob(doc_id, f"Doc {i}", "r", "", datetime(2026, 12, 5, i, tzinfo=UTC))
        )
    store.set_status(OLD, DocumentStatus.READY, pdf=True)
    store.set_status(NEW, DocumentStatus.READY)
    store.set_status(BUSY, DocumentStatus.WORKING)
    return store


def client(store: InMemoryDocuments | None) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[deps.get_settings] = make_settings
    app.dependency_overrides[deps.get_documents] = lambda: store
    return TestClient(app)


async def test_list_newest_first() -> None:
    res = client(await seeded()).get(P, headers=AUTH)
    assert res.status_code == 200
    docs = res.json()["documents"]
    assert [d["id"] for d in docs] == [BUSY, NEW, OLD]
    assert docs[2] == {
        "id": OLD,
        "title": "Doc 0",
        "status": "ready",
        "created": "2026-12-05T00:00:00Z",
        "reason": "",
        "has_pdf": True,
    }


async def test_requires_bearer() -> None:
    assert client(await seeded()).get(P).status_code == 401


async def test_html_is_sandboxed() -> None:
    res = client(await seeded()).get(f"{P}/{OLD}/html", headers=AUTH)
    assert res.status_code == 200
    assert res.headers["content-type"] == "text/html; charset=utf-8"
    assert res.headers["content-security-policy"] == "sandbox"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.content == READER + b"<html></html>"


def test_the_phone_reader_goes_right_after_the_doctype() -> None:
    page = b"\xef\xbb\xbf\n<!DOCTYPE html>\n<html><table></table></html>"
    head, tail = b"\xef\xbb\xbf\n<!DOCTYPE html>", b"\n<html><table></table></html>"
    assert for_viewer(page) == head + READER + tail
    assert for_viewer(b"<p>oi</p>") == READER + b"<p>oi</p>"
    assert b"@media screen and (max-width: 720px)" in READER  # never the PDF's print layout


async def test_pdf() -> None:
    res = client(await seeded()).get(f"{P}/{OLD}/pdf", headers=AUTH)
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-security-policy"] == "sandbox"
    assert res.headers["x-content-type-options"] == "nosniff"


async def test_not_ready_or_unknown_is_404() -> None:
    c = client(await seeded())
    assert c.get(f"{P}/{BUSY}/html", headers=AUTH).status_code == 404
    assert c.get(f"{P}/{NEW}/pdf", headers=AUTH).status_code == 404
    assert c.get(f"{P}/{'d' * 12}/html", headers=AUTH).status_code == 404
    assert c.delete(f"{P}/{'d' * 12}", headers=AUTH).status_code == 404


async def test_bad_id_is_422() -> None:
    c = client(await seeded())
    assert c.get(f"{P}/..x..x..x../html", headers=AUTH).status_code == 422
    assert c.get(f"{P}/abc/pdf", headers=AUTH).status_code == 422
    assert c.delete(f"{P}/ABCDEFABCDEF", headers=AUTH).status_code == 422


async def test_delete() -> None:
    c = client(await seeded())
    assert c.delete(f"{P}/{OLD}", headers=AUTH).status_code == 204
    assert [d["id"] for d in c.get(P, headers=AUTH).json()["documents"]] == [BUSY, NEW]
    assert c.delete(f"{P}/{BUSY}", headers=AUTH).status_code == 409


async def test_unconfigured_is_503() -> None:
    res = client(None).get(P, headers=AUTH)
    assert res.status_code == 503
    assert res.json()["detail"] == "Documentos não configurados"


async def test_store_failure_is_502() -> None:
    c = client(BrokenDocuments())
    for res in (
        c.get(P, headers=AUTH),
        c.get(f"{P}/{OLD}/html", headers=AUTH),
        c.delete(f"{P}/{OLD}", headers=AUTH),
    ):
        assert res.status_code == 502
        assert "disk" not in res.text
