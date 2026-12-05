from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.adapters.files.documents_dir import FileDocuments
from app.domain.documents import Document, DocumentJob, DocumentStatus

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(sys.platform == "win32", reason="the worker is a bash script on Linux"),
]

WORKER = Path(__file__).resolve().parents[4] / "deploy" / "docs-worker" / "docs-worker.sh"
NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
A, B = "0123456789ab", "ba9876543210"
REQUEST = "Brasil — “colônia” \n 🇧🇷"

CLAUDE_WRITES = r"""printf '%s\n' "$@" > "$STUB_OUT/argv"
cat > "$STUB_OUT/stdin"
pwd > "$STUB_OUT/cwd"
printf '<h1>ok</h1>' > index.html"""
COPY_PDF = 'cp "$1" "$2"'


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "docs"
        self.root.mkdir()
        self.out = tmp_path / "out"
        self.out.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.store = FileDocuments(self.root)

    def stub(self, name: str, body: str) -> Path:
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    async def submit(self, doc_id: str = A, attachment: str = "", age: int = 0) -> None:
        await self.store.submit(DocumentJob(doc_id, "História do Brasil", REQUEST, attachment, NOW))
        stamp = 1_700_000_000 - age
        os.utime(self.root / "inbox" / f"{doc_id}.json", (stamp, stamp))

    def run(
        self, claude: str = CLAUDE_WRITES, render: str = COPY_PDF, timeout: str = "20s"
    ) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": os.environ["PATH"],
            "DOCS_ROOT": str(self.root),
            "CLAUDE_BIN": str(self.stub("claude", claude)),
            "RENDER_PDF": str(self.stub("render", render)),
            "DOCS_TIMEOUT": timeout,
            "PROMPT_FILE": str(self.out / "prompt.md"),
            "STUB_OUT": str(self.out),
        }
        return subprocess.run(
            ["bash", str(WORKER)], env=env, capture_output=True, text=True, timeout=60, check=False
        )

    async def doc(self, doc_id: str = A) -> Document:
        return next(d for d in await self.store.all() if d.id == doc_id)

    def reason(self, doc_id: str = A) -> str:
        return (self.root / doc_id / "failed").read_text(encoding="utf-8").splitlines()[0]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


async def test_job_becomes_a_ready_document_with_pdf(rig: Rig) -> None:
    await rig.submit()
    done = rig.run()
    assert done.returncode == 0, done.stderr
    folder = rig.root / A
    assert (folder / "done").exists()
    assert (folder / "job.json").exists()
    assert (folder / "index.html").read_text() == "<h1>ok</h1>"
    assert (folder / "documento.pdf").read_text() == "<h1>ok</h1>"
    assert list((rig.root / "inbox").iterdir()) == []
    assert Path((rig.out / "cwd").read_text().strip()) == folder / "work"
    doc = await rig.doc()
    assert doc.status is DocumentStatus.READY
    assert doc.has_pdf
    assert REQUEST not in done.stdout + done.stderr
    assert A in done.stdout


async def test_claude_gets_the_job_text_unchanged_and_the_confined_flags(rig: Rig) -> None:
    await rig.submit(attachment="gastos: 50 mercado")
    rig.run()
    stdin = (rig.out / "stdin").read_text(encoding="utf-8")
    assert "História do Brasil" in stdin
    assert REQUEST in stdin
    assert "gastos: 50 mercado" in stdin
    argv = (rig.out / "argv").read_text().splitlines()
    assert argv[argv.index("--tools") + 1] == "Write,Edit,WebSearch,WebFetch"
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--setting-sources") + 1] == "user"
    assert argv[argv.index("--append-system-prompt-file") + 1] == str(rig.out / "prompt.md")
    assert {"-p", "Write(./**)", "Edit(./**)", "--strict-mcp-config"} <= set(argv)
    assert not [a for a in argv if "Read" in a or "Bash" in a or "acceptEdits" in a]


async def test_no_attachment_leaves_no_attachment_label(rig: Rig) -> None:
    await rig.submit()
    rig.run()
    assert "Anexo" not in (rig.out / "stdin").read_text(encoding="utf-8")


async def test_claude_writing_nothing_fails_the_job(rig: Rig) -> None:
    await rig.submit()
    assert rig.run(claude="cat > /dev/null").returncode == 0
    doc = await rig.doc()
    assert doc.status is DocumentStatus.FAILED
    assert rig.reason() == "o Claude não gerou o documento"


async def test_claude_past_the_timeout_fails_the_job(rig: Rig) -> None:
    await rig.submit()
    assert rig.run(claude=CLAUDE_WRITES + "\nexec sleep 30", timeout="1s").returncode == 0
    assert (await rig.doc()).status is DocumentStatus.FAILED
    assert rig.reason() == "tempo esgotado"
    assert not (rig.root / A / "index.html").exists()


async def test_interrupted_job_is_failed_at_start(rig: Rig) -> None:
    await rig.submit()
    (rig.root / A).mkdir()
    (rig.root / "inbox" / f"{A}.json").rename(rig.root / A / "job.json")
    (rig.root / A / "working").touch()
    assert rig.run().returncode == 0
    assert (await rig.doc()).status is DocumentStatus.FAILED
    assert rig.reason() == "interrompido"
    assert not (rig.out / "argv").exists()


async def test_finished_jobs_are_left_alone_at_start(rig: Rig) -> None:
    await rig.submit()
    rig.run()
    rig.run()
    assert not (rig.root / A / "failed").exists()


async def test_render_failure_still_gives_done_without_pdf(rig: Rig) -> None:
    await rig.submit()
    assert rig.run(render='echo partial > "$2"; exit 1').returncode == 0
    doc = await rig.doc()
    assert doc.status is DocumentStatus.READY
    assert not doc.has_pdf


async def test_inbox_file_deleted_before_it_is_taken_is_skipped(rig: Rig) -> None:
    await rig.submit(A, age=60)
    await rig.submit(B)
    vanish = f'rm -f "$STUB_OUT/../docs/inbox/{B}.json"\n' + CLAUDE_WRITES
    done = rig.run(claude=vanish)
    assert done.returncode == 0, done.stderr
    assert (await rig.doc(A)).status is DocumentStatus.READY
    assert not (rig.root / B).exists()
    assert [d.id for d in await rig.store.all()] == [A]


async def test_jobs_run_oldest_first(rig: Rig) -> None:
    await rig.submit(B, age=60)
    await rig.submit(A)
    order = 'basename "$(dirname "$PWD")" >> "$STUB_OUT/order"\n' + CLAUDE_WRITES
    rig.run(claude=order)
    assert (rig.out / "order").read_text().split() == [B, A]


def test_stale_temp_files_are_dropped_and_fresh_ones_kept(rig: Rig) -> None:
    inbox = rig.root / "inbox"
    inbox.mkdir()
    stale, fresh = inbox / f".{A}.tmp", inbox / f".{B}.tmp"
    stale.write_text("{")
    fresh.write_text("{")
    os.utime(stale, (1_700_000_000, 1_700_000_000))
    assert rig.run().returncode == 0
    assert not stale.exists()
    assert fresh.exists()
