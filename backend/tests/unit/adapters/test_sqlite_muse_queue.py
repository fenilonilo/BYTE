from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.adapters.sqlite.muse_queue import SCHEMA, SqliteMuseQueue
from app.domain.exceptions import MuseError
from app.domain.muse import MuseTaskStatus

NOW = datetime(2026, 12, 8, tzinfo=UTC)


def _queue(tmp_path: Path) -> SqliteMuseQueue:
    return SqliteMuseQueue(tmp_path / "muse.db", tmp_path / "history.json", lambda: NOW)


def test_schema_matches_bridge() -> None:
    root = Path(__file__).resolve().parents[4]
    assert (root / "deploy/muse-bridge/schema.sql").read_text() == SCHEMA


async def test_missing_directory_raises_muse_error(tmp_path: Path) -> None:
    queue = SqliteMuseQueue(tmp_path / "nope" / "muse.db", tmp_path / "h.json", lambda: NOW)
    with pytest.raises(MuseError) as info:
        await queue.submit("x")
    assert info.value.__cause__ is not None


async def test_locked_db_raises_muse_error(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    await queue.submit("x")
    with closing(sqlite3.connect(tmp_path / "muse.db", isolation_level=None)) as other:
        other.execute("BEGIN EXCLUSIVE")
        start = time.monotonic()
        with pytest.raises(MuseError):
            await queue.submit("y")
        assert time.monotonic() - start < 5


async def test_row_written_by_bridge_is_read(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    task = await queue.submit("x")
    with closing(sqlite3.connect(tmp_path / "muse.db")) as conn, conn:
        conn.execute("UPDATE tasks SET status='done', result='pronto' WHERE id=?", (task.id,))
    got = await queue.unannounced_finished()
    assert [(t.id, t.status, t.result) for t in got] == [(task.id, MuseTaskStatus.DONE, "pronto")]


async def test_local_clock_is_stored_as_utc(tmp_path: Path) -> None:
    local = ZoneInfo("America/Sao_Paulo")
    now = [datetime(2026, 12, 8, 9, 0, tzinfo=local)]
    queue = SqliteMuseQueue(tmp_path / "muse.db", tmp_path / "h.json", lambda: now[0])
    task = await queue.submit("x")
    with closing(sqlite3.connect(tmp_path / "muse.db")) as conn:
        created, expires = conn.execute("SELECT created_at, expires_at FROM tasks").fetchone()
    assert created == "2026-12-08T12:00:00+00:00"
    assert expires == "2026-12-09T12:00:00+00:00"
    now[0] += timedelta(hours=24) - timedelta(seconds=1)
    assert await queue.unannounced_finished() == ()
    now[0] += timedelta(seconds=1)
    assert [t.id for t in await queue.unannounced_finished()] == [task.id]
    assert await queue.get(task.id) is not None


async def test_wrong_shape_history_raises_muse_error(tmp_path: Path) -> None:
    (tmp_path / "history.json").write_text("[1]", encoding="utf-8")
    with pytest.raises(MuseError):
        await _queue(tmp_path).recent(5)
