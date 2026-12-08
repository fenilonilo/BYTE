import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

import task_queue as q

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


@pytest.fixture
def con(tmp_path):
    return q.connect(str(tmp_path / "bridge.db"))


def insert(con: sqlite3.Connection, id: str, now: datetime) -> None:
    con.execute(
        "INSERT INTO tasks (id, created_at, expires_at, instruction) VALUES (?, ?, ?, ?)",
        (id, iso(now), iso(now + timedelta(hours=24)), f"do {id}"),
    )


def row(con: sqlite3.Connection, id: str) -> sqlite3.Row:
    return con.execute("SELECT * FROM tasks WHERE id = ?", (id,)).fetchone()


def test_take_next_returns_oldest_and_reserves(con):
    insert(con, "bbbbbbbbbbbb", NOW + timedelta(minutes=1))
    insert(con, "aaaaaaaaaaaa", NOW)
    got = q.take_next(con, NOW)
    assert got is not None
    assert set(got) == {"task_id", "instruction", "attempt", "reserved_until"}
    assert got["task_id"] == "aaaaaaaaaaaa"
    assert got["attempt"] == 1
    r = row(con, "aaaaaaaaaaaa")
    assert r["status"] == "running"
    assert r["attempts"] == 1
    assert r["reserved_until"] == iso(NOW + timedelta(minutes=30))
    assert got["reserved_until"] == r["reserved_until"]


def test_take_next_empty_returns_none(con):
    assert q.take_next(con, NOW) is None


def test_take_next_skips_running_until_reservation_lapses(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    q.take_next(con, NOW)
    assert q.take_next(con, NOW + timedelta(minutes=29)) is None
    again = q.take_next(con, NOW + timedelta(minutes=31))
    assert again is not None
    assert again["task_id"] == "aaaaaaaaaaaa"
    assert again["attempt"] == 2


def test_lapsed_reservation_after_three_attempts_fails(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    t = NOW
    for _ in range(3):
        assert q.take_next(con, t) is not None
        t += timedelta(minutes=31)
    assert q.take_next(con, t) is None
    r = row(con, "aaaaaaaaaaaa")
    assert r["status"] == "failed"
    assert r["error"] == "reserva expirou sem resultado"


def test_pending_past_expiry_becomes_expired(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    assert q.take_next(con, NOW + timedelta(hours=25)) is None
    assert row(con, "aaaaaaaaaaaa")["status"] == "expired"


def test_submit_only_from_running(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    assert q.submit(con, "aaaaaaaaaaaa", "ok", NOW) is False
    q.take_next(con, NOW)
    assert q.submit(con, "aaaaaaaaaaaa", "ok", NOW) is True
    r = row(con, "aaaaaaaaaaaa")
    assert r["status"] == "done"
    assert r["result"] == "ok"
    assert r["finished_at"] == iso(NOW)
    assert r["reserved_until"] is None
    assert q.submit(con, "aaaaaaaaaaaa", "again", NOW) is False


def test_submit_unknown_id_false(con):
    assert q.submit(con, "nope", "x", NOW) is False


def test_submit_truncates_result_to_20000(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    q.take_next(con, NOW)
    q.submit(con, "aaaaaaaaaaaa", "x" * 25000, NOW)
    assert len(row(con, "aaaaaaaaaaaa")["result"]) == 20000


def test_fail_retry_returns_to_pending_until_third_attempt(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    t = NOW
    for _ in range(2):
        q.take_next(con, t)
        assert q.fail(con, "aaaaaaaaaaaa", "boom", True, t) is True
        r = row(con, "aaaaaaaaaaaa")
        assert r["status"] == "pending"
        assert r["reserved_until"] is None
    q.take_next(con, t)
    assert q.fail(con, "aaaaaaaaaaaa", "boom", True, t) is True
    assert row(con, "aaaaaaaaaaaa")["status"] == "failed"


def test_fail_final(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    q.take_next(con, NOW)
    assert q.fail(con, "aaaaaaaaaaaa", "e" * 3000, False, NOW) is True
    r = row(con, "aaaaaaaaaaaa")
    assert r["status"] == "failed"
    assert len(r["error"]) == 2000
    assert r["finished_at"] == iso(NOW)


def test_fail_not_running_false(con):
    insert(con, "aaaaaaaaaaaa", NOW)
    assert q.fail(con, "aaaaaaaaaaaa", "x", False, NOW) is False


def test_counts_has_every_status(con):
    assert q.counts(con, NOW) == {
        "pending": 0,
        "running": 0,
        "done": 0,
        "failed": 0,
        "expired": 0,
    }
    insert(con, "aaaaaaaaaaaa", NOW)
    assert q.counts(con, NOW)["pending"] == 1
