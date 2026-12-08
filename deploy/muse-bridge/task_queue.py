"""SQLite task queue shared with Byte's backend (schema.sql is the contract)."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

MAX_ATTEMPTS = 3
RESERVATION = timedelta(minutes=30)
MAX_RESULT = 20_000
MAX_ERROR = 2_000
STATUSES = ("pending", "running", "done", "failed", "expired")
LAPSED_ERROR = "reserva expirou sem resultado"


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.executescript((Path(__file__).parent / "schema.sql").read_text())
    return con


@contextmanager
def _tx(con: sqlite3.Connection, now: datetime) -> Generator[None]:
    con.execute("BEGIN IMMEDIATE")
    try:
        ts = _iso(now)
        con.execute(
            "UPDATE tasks SET status='expired', finished_at=? "
            "WHERE status='pending' AND expires_at <= ?",
            (ts, ts),
        )
        con.execute(
            "UPDATE tasks SET status='failed', error=?, finished_at=?, reserved_until=NULL "
            "WHERE status='running' AND reserved_until <= ? AND attempts >= ?",
            (LAPSED_ERROR, ts, ts, MAX_ATTEMPTS),
        )
        yield
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def take_next(con: sqlite3.Connection, now: datetime) -> dict[str, object] | None:
    ts = _iso(now)
    with _tx(con, now):
        r = con.execute(
            "SELECT id, instruction, attempts FROM tasks "
            "WHERE status='pending' OR (status='running' AND reserved_until <= ?) "
            "ORDER BY created_at, id LIMIT 1",
            (ts,),
        ).fetchone()
        if r is None:
            return None
        until = _iso(now + RESERVATION)
        con.execute(
            "UPDATE tasks SET status='running', attempts=attempts+1, reserved_until=? WHERE id=?",
            (until, r["id"]),
        )
        return {
            "task_id": r["id"],
            "instruction": r["instruction"],
            "attempt": r["attempts"] + 1,
            "reserved_until": until,
        }


def submit(con: sqlite3.Connection, task_id: str, result: str, now: datetime) -> bool:
    with _tx(con, now):
        cur = con.execute(
            "UPDATE tasks SET status='done', result=?, finished_at=?, reserved_until=NULL "
            "WHERE id=? AND status='running'",
            (result[:MAX_RESULT], _iso(now), task_id),
        )
        return cur.rowcount == 1


def fail(con: sqlite3.Connection, task_id: str, reason: str, retry: bool, now: datetime) -> bool:
    with _tx(con, now):
        r = con.execute(
            "SELECT attempts FROM tasks WHERE id=? AND status='running'", (task_id,)
        ).fetchone()
        if r is None:
            return False
        if retry and r["attempts"] < MAX_ATTEMPTS:
            con.execute(
                "UPDATE tasks SET status='pending', reserved_until=NULL WHERE id=?",
                (task_id,),
            )
        else:
            con.execute(
                "UPDATE tasks SET status='failed', error=?, finished_at=?, "
                "reserved_until=NULL WHERE id=?",
                (reason[:MAX_ERROR], _iso(now), task_id),
            )
        return True


def counts(con: sqlite3.Connection, now: datetime) -> dict[str, int]:
    with _tx(con, now):
        out: dict[str, int] = dict.fromkeys(STATUSES, 0)
        for r in con.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status"):
            out[r["status"]] = r["n"]
        return out
