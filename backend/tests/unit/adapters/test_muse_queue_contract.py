from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.adapters.memory.in_memory_muse import InMemoryMuseQueue
from app.domain.muse import MuseTaskStatus

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.ports.muse_queue import MuseQueuePort


@dataclass
class Harness:
    queue: MuseQueuePort
    finish: Callable[..., None]  # (task_id, status, result=None, error=None), as the bridge would
    advance: Callable[[timedelta], None]


def _memory() -> Harness:
    now = [datetime(2026, 12, 8, tzinfo=UTC)]
    queue = InMemoryMuseQueue(lambda: now[0])

    def advance(delta: timedelta) -> None:
        now[0] += delta

    return Harness(queue, queue.finish, advance)


@pytest.fixture(params=["memory"])
def h(request: pytest.FixtureRequest) -> Harness:
    return {"memory": _memory}[request.param]()


async def test_submit_returns_pending_with_12_hex_id(h: Harness) -> None:
    task = await h.queue.submit("faça uma música")
    assert re.fullmatch(r"[0-9a-f]{12}", task.id)
    assert task.status is MuseTaskStatus.PENDING
    assert await h.queue.get(task.id) == task


async def test_get_unknown_is_none(h: Harness) -> None:
    assert await h.queue.get("000000000000") is None


async def test_recent_newest_first_and_limited(h: Harness) -> None:
    ids = []
    for i in range(3):
        ids.append((await h.queue.submit(f"t{i}")).id)
        h.advance(timedelta(seconds=1))
    got = await h.queue.recent(2)
    assert [t.id for t in got] == [ids[2], ids[1]]


async def test_unannounced_finished_lists_done_failed_expired_only(h: Harness) -> None:
    a = await h.queue.submit("a")
    b = await h.queue.submit("b")
    c = await h.queue.submit("c")
    d = await h.queue.submit("d")
    h.finish(a.id, MuseTaskStatus.DONE, "ok")
    h.finish(b.id, MuseTaskStatus.FAILED, None, "bad")
    h.finish(c.id, MuseTaskStatus.EXPIRED)
    h.finish(d.id, MuseTaskStatus.RUNNING)
    await h.queue.submit("e")
    got = {t.id: t for t in await h.queue.unannounced_finished()}
    assert set(got) == {a.id, b.id, c.id}
    assert got[a.id].result == "ok"
    assert got[b.id].error == "bad"


async def test_overdue_pending_is_expired_by_byte(h: Harness) -> None:
    task = await h.queue.submit("x")
    h.advance(timedelta(hours=24, seconds=1))
    got = await h.queue.unannounced_finished()
    assert [(t.id, t.status) for t in got] == [(task.id, MuseTaskStatus.EXPIRED)]


async def test_archive_removes_from_unannounced_but_get_still_finds_it(h: Harness) -> None:
    task = await h.queue.submit("x")
    h.finish(task.id, MuseTaskStatus.DONE, "ok")
    await h.queue.archive(task.id)
    assert await h.queue.unannounced_finished() == ()
    found = await h.queue.get(task.id)
    assert found is not None
    assert found.result == "ok"
    assert [t.id for t in await h.queue.recent(5)] == [task.id]


async def test_archive_is_idempotent(h: Harness) -> None:
    task = await h.queue.submit("x")
    h.finish(task.id, MuseTaskStatus.DONE, "ok")
    await h.queue.archive(task.id)
    await h.queue.archive(task.id)
    await h.queue.archive("000000000000")
    assert await h.queue.get(task.id) is not None


async def test_history_keeps_last_20(h: Harness) -> None:
    ids = []
    for i in range(21):
        task = await h.queue.submit(f"t{i}")
        h.finish(task.id, MuseTaskStatus.DONE, "ok")
        await h.queue.archive(task.id)
        ids.append(task.id)
        h.advance(timedelta(seconds=1))
    assert await h.queue.get(ids[0]) is None
    assert await h.queue.get(ids[1]) is not None
    assert await h.queue.get(ids[20]) is not None
