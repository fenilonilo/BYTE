from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar
from uuid import uuid4

from app.domain.exceptions import MuseError
from app.domain.muse import EXPIRY, FINISHED, MuseTask, MuseTaskStatus
from app.ports.muse_queue import MuseQueuePort

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

T = TypeVar("T")

HISTORY = 20
# built from the enum, never from input
_FINISHED_SQL = ",".join(f"'{s.value}'" for s in FINISHED)
_SELECT = "SELECT id, instruction, status, created_at, result, error FROM tasks"

# Must equal deploy/muse-bridge/schema.sql: the bridge opens the same file.
SCHEMA = """CREATE TABLE IF NOT EXISTS tasks (
    id             TEXT PRIMARY KEY,
    created_at     TEXT NOT NULL,
    expires_at     TEXT NOT NULL,
    instruction    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    attempts       INTEGER NOT NULL DEFAULT 0,
    reserved_until TEXT,
    result         TEXT,
    error          TEXT,
    finished_at    TEXT,
    announced      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, created_at);
"""


def _task(row: tuple[Any, ...]) -> MuseTask:
    return MuseTask(
        id=row[0],
        instruction=row[1],
        status=MuseTaskStatus(row[2]),
        created_at=datetime.fromisoformat(row[3]),
        result=row[4],
        error=row[5],
    )


def _encode(t: MuseTask) -> dict[str, str | None]:
    return {
        "id": t.id,
        "instruction": t.instruction,
        "status": t.status.value,
        "created_at": t.created_at.isoformat(timespec="seconds"),
        "result": t.result,
        "error": t.error,
    }


def _decode(raw: dict[str, Any]) -> MuseTask:
    return _task(
        (
            raw["id"],
            raw["instruction"],
            raw["status"],
            raw["created_at"],
            raw["result"],
            raw["error"],
        )
    )


class SqliteMuseQueue(MuseQueuePort):
    """Tasks in the SQLite file shared with the bridge; announced ones move to Byte's own JSON."""

    # ponytail: one connection per call, fine for a handful of tasks a day

    def __init__(self, db_path: Path, history_path: Path, clock: Callable[[], datetime]) -> None:
        self._db = db_path
        self._history = history_path
        self._clock = clock
        self._lock = asyncio.Lock()

    async def _run(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        def work() -> T:
            try:
                with closing(sqlite3.connect(self._db, timeout=2)) as conn:
                    conn.execute("PRAGMA busy_timeout=2000")
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.executescript(SCHEMA)
                    with conn:
                        return fn(conn)
            except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as exc:
                raise MuseError("Muse queue unavailable") from exc

        return await asyncio.to_thread(work)

    def _read_history(self) -> list[MuseTask]:
        if not self._history.exists():
            return []
        raw: list[dict[str, Any]] = json.loads(self._history.read_text(encoding="utf-8"))
        return [_decode(r) for r in raw]

    def _write_history(self, tasks: list[MuseTask]) -> None:
        tmp = self._history.with_suffix(".tmp")
        tmp.write_text(json.dumps([_encode(t) for t in tasks[-HISTORY:]]), encoding="utf-8")
        os.replace(tmp, self._history)

    async def submit(self, instruction: str) -> MuseTask:
        created = self._clock().astimezone(UTC).replace(microsecond=0)
        task = MuseTask(uuid4().hex[:12], instruction, MuseTaskStatus.PENDING, created)

        def insert(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO tasks (id, created_at, expires_at, instruction) VALUES (?,?,?,?)",
                (
                    task.id,
                    created.isoformat(timespec="seconds"),
                    (created + EXPIRY).isoformat(timespec="seconds"),
                    instruction,
                ),
            )

        await self._run(insert)
        return task

    async def get(self, task_id: str) -> MuseTask | None:
        def find(conn: sqlite3.Connection) -> MuseTask | None:
            row = conn.execute(_SELECT + " WHERE id=?", (task_id,)).fetchone()
            if row is not None:
                return _task(row)
            return next((t for t in self._read_history() if t.id == task_id), None)

        return await self._run(find)

    async def recent(self, limit: int) -> tuple[MuseTask, ...]:
        def newest(conn: sqlite3.Connection) -> tuple[MuseTask, ...]:
            rows = conn.execute(
                _SELECT + " ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            merged = {t.id: t for t in self._read_history()}
            merged.update(
                (t.id, t) for t in map(_task, rows)
            )  # live wins over a half-archived copy
            ordered = sorted(merged.values(), key=lambda t: (t.created_at, t.id), reverse=True)
            return tuple(ordered[:limit])

        return await self._run(newest)

    async def unannounced_finished(self) -> tuple[MuseTask, ...]:
        now = self._clock().astimezone(UTC).isoformat(timespec="seconds")

        def finished(conn: sqlite3.Connection) -> tuple[MuseTask, ...]:
            conn.execute(
                "UPDATE tasks SET status='expired', finished_at=? "
                "WHERE status='pending' AND expires_at <= ?",
                (now, now),
            )
            rows = conn.execute(
                f"{_SELECT} WHERE status IN ({_FINISHED_SQL}) AND announced=0"
                " ORDER BY created_at, id"
            ).fetchall()
            return tuple(map(_task, rows))

        return await self._run(finished)

    async def archive(self, task_id: str) -> None:
        def move(conn: sqlite3.Connection) -> None:
            row = conn.execute(
                f"{_SELECT} WHERE id=? AND status IN ({_FINISHED_SQL})",
                (task_id,),
            ).fetchone()
            if row is None:
                return
            conn.execute("UPDATE tasks SET announced=1 WHERE id=?", (task_id,))
            task = _task(row)
            kept = [t for t in self._read_history() if t.id != task_id]
            self._write_history([*kept, task])
            conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))

        async with self._lock:
            await self._run(move)
