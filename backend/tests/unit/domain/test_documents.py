from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.documents import Document, DocumentStatus, document_id, is_valid_id, stalled

T1 = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


def doc(status: DocumentStatus, age_min: int) -> Document:
    return Document("a" * 12, "t", status, T1 - timedelta(minutes=age_min))


def test_same_key_at_two_times_gives_two_valid_ids() -> None:
    a, b = document_id("call-0", T1), document_id("call-0", T1 + timedelta(seconds=1))
    assert a != b
    assert is_valid_id(a)
    assert is_valid_id(b)


def test_invalid_ids() -> None:
    assert not is_valid_id("../etc")
    assert not is_valid_id("ABCDEF012345")
    assert not is_valid_id("abcdef0123456")


def test_stalled_when_queued_six_minutes_and_none_working() -> None:
    assert stalled([doc(DocumentStatus.QUEUED, 6)], T1)


def test_not_stalled_when_one_is_working() -> None:
    assert not stalled([doc(DocumentStatus.QUEUED, 6), doc(DocumentStatus.WORKING, 6)], T1)


def test_not_stalled_at_four_minutes() -> None:
    assert not stalled([doc(DocumentStatus.QUEUED, 4)], T1)
