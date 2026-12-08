# pyright: basic
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def insert(con: sqlite3.Connection, id: str, now: datetime) -> None:
    con.execute(
        "INSERT INTO tasks (id, created_at, expires_at, instruction) VALUES (?, ?, ?, ?)",
        (id, iso(now), iso(now + timedelta(hours=24)), f"do {id}"),
    )
