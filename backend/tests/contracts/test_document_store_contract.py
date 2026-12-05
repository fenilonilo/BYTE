from __future__ import annotations

import json
import os
import stat
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol

import pytest

from app.adapters.files.documents_dir import FileDocuments
from app.adapters.memory.in_memory_documents import InMemoryDocuments
from app.domain.documents import DocumentJob, DocumentStatus
from app.domain.exceptions import DocumentBusyError, DocumentError, DocumentNotFoundError

if TYPE_CHECKING:
    from pathlib import Path

    from app.ports.document_store import DocumentStorePort

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
ID = "0123456789ab"


def job(doc_id: str = ID, created: datetime = NOW) -> DocumentJob:
    return DocumentJob(doc_id, "Brasil — colônia", 'pedido "x"\n🇧🇷', "", created)


class Rig(Protocol):
    @property
    def store(self) -> DocumentStorePort: ...

    def take(self, doc_id: str) -> None: ...
    def work(self, doc_id: str) -> None: ...
    def finish(self, doc_id: str, pdf: bool = False) -> None: ...
    def fail(self, doc_id: str, reason: str) -> None: ...


class FileRig:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.store: DocumentStorePort = FileDocuments(root)

    def take(self, doc_id: str) -> None:
        folder = self.root / doc_id
        folder.mkdir()
        (self.root / "inbox" / f"{doc_id}.json").rename(folder / "job.json")

    def work(self, doc_id: str) -> None:
        self.take(doc_id)
        (self.root / doc_id / "working").touch()

    def finish(self, doc_id: str, pdf: bool = False) -> None:
        folder = self.root / doc_id
        (folder / "index.html").write_bytes(b"<h1>oi</h1>")
        if pdf:
            (folder / "documento.pdf").write_bytes(b"%PDF")
        (folder / "done").touch()

    def fail(self, doc_id: str, reason: str) -> None:
        (self.root / doc_id / "failed").write_text(reason + "\nsegunda linha", encoding="utf-8")


class MemoryRig:
    def __init__(self) -> None:
        self.store: InMemoryDocuments = InMemoryDocuments()

    def take(self, doc_id: str) -> None: ...

    def work(self, doc_id: str) -> None:
        self.store.set_status(doc_id, DocumentStatus.WORKING)

    def finish(self, doc_id: str, pdf: bool = False) -> None:
        self.store.set_status(doc_id, DocumentStatus.READY, pdf=pdf)

    def fail(self, doc_id: str, reason: str) -> None:
        self.store.set_status(doc_id, DocumentStatus.FAILED, reason)


@pytest.fixture(params=["file", "memory"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    if request.param == "memory":
        return MemoryRig()
    (tmp_path / "inbox").mkdir()
    return FileRig(tmp_path)


async def test_submit_shows_queued_with_title(rig: Rig) -> None:
    await rig.store.submit(job())
    (d,) = await rig.store.all()
    assert (d.id, d.title, d.status, d.created) == (ID, "Brasil — colônia", "queued", NOW)


async def test_working_marker(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    assert (await rig.store.all())[0].status is DocumentStatus.WORKING


async def test_done_is_ready_and_serves_html(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    rig.finish(ID)
    assert (await rig.store.all())[0].status is DocumentStatus.READY
    assert await rig.store.file(ID, "index.html") == b"<h1>oi</h1>" or isinstance(rig, MemoryRig)


async def test_failed_carries_first_line_reason(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    rig.fail(ID, "interrompido")
    d = (await rig.store.all())[0]
    assert d.status is DocumentStatus.FAILED
    assert d.reason == "interrompido"


async def test_file_of_non_ready_or_unknown_raises(rig: Rig) -> None:
    await rig.store.submit(job())
    with pytest.raises(DocumentNotFoundError):
        await rig.store.file(ID, "index.html")
    with pytest.raises(DocumentNotFoundError):
        await rig.store.file("ffffffffffff", "index.html")


async def test_pdf_only_when_present(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    rig.finish(ID)
    assert not (await rig.store.all())[0].has_pdf
    with pytest.raises(DocumentNotFoundError):
        await rig.store.file(ID, "documento.pdf")


async def test_has_pdf_follows_file(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    rig.finish(ID, pdf=True)
    assert (await rig.store.all())[0].has_pdf
    assert await rig.store.file(ID, "documento.pdf") == b"%PDF"


async def test_delete_working_is_busy(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    with pytest.raises(DocumentBusyError):
        await rig.store.delete(ID)


async def test_delete_queued_removes_it(rig: Rig) -> None:
    await rig.store.submit(job())
    await rig.store.delete(ID)
    assert await rig.store.all() == ()


async def test_delete_ready_removes_it(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    rig.finish(ID)
    await rig.store.delete(ID)
    assert await rig.store.all() == ()


async def test_mark_announced(rig: Rig) -> None:
    await rig.store.submit(job())
    rig.work(ID)
    rig.finish(ID)
    assert not (await rig.store.all())[0].announced
    await rig.store.mark_announced(ID)
    assert (await rig.store.all())[0].announced


async def test_newest_first(rig: Rig) -> None:
    await rig.store.submit(job("aaaaaaaaaaaa", NOW))
    await rig.store.submit(job("bbbbbbbbbbbb", NOW.replace(hour=11)))
    assert [d.id for d in await rig.store.all()] == ["bbbbbbbbbbbb", "aaaaaaaaaaaa"]


@pytest.mark.parametrize("bad", ["../etc", "short", "ABCDEFABCDEF"])
async def test_invalid_id_is_not_found(rig: Rig, bad: str) -> None:
    for call in (
        rig.store.delete(bad),
        rig.store.mark_announced(bad),
        rig.store.file(bad, "index.html"),
    ):
        with pytest.raises(DocumentNotFoundError):
            await call


async def test_file_store_missing_root_raises_document_error(tmp_path: Path) -> None:
    with pytest.raises(DocumentError):
        await FileDocuments(tmp_path / "nope").all()


async def test_file_store_inbox_file_mode_and_content(tmp_path: Path) -> None:
    (tmp_path / "inbox").mkdir()
    await FileDocuments(tmp_path).submit(job())
    path = tmp_path / "inbox" / f"{ID}.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o660
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["title"] == "Brasil — colônia"
    assert raw["request"] == 'pedido "x"\n🇧🇷'
    assert raw["created"] == NOW.isoformat()
    assert list((tmp_path / "inbox").glob(".*")) == []


async def test_file_store_creates_the_inbox_group_writable(tmp_path: Path) -> None:
    await FileDocuments(tmp_path).submit(job())
    assert stat.S_IMODE((tmp_path / "inbox").stat().st_mode) == 0o2770


async def test_file_store_skips_corrupt_job(tmp_path: Path) -> None:
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / f"{ID}.json").write_text("{bad", encoding="utf-8")
    assert await FileDocuments(tmp_path).all() == ()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
@pytest.mark.parametrize("hidden", ["job.json", "failed"])
async def test_file_store_one_unreadable_document_does_not_blank_the_list(
    tmp_path: Path, hidden: str
) -> None:
    (tmp_path / "inbox").mkdir()
    rig = FileRig(tmp_path)
    await rig.store.submit(job("aaaaaaaaaaaa"))
    await rig.store.submit(job("bbbbbbbbbbbb", NOW.replace(hour=11)))
    rig.work("aaaaaaaaaaaa")
    rig.fail("aaaaaaaaaaaa", "interrompido")
    target = tmp_path / "aaaaaaaaaaaa" / hidden
    target.chmod(0)
    try:
        ids = [d.id for d in await rig.store.all()]
    finally:
        target.chmod(0o660)
    assert "bbbbbbbbbbbb" in ids
