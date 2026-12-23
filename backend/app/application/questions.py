"""What Byte asked the owner and still waits to hear."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast

from app.domain.exceptions import ToolArgumentError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from app.ports.state import StatePort

    Handler = Callable[[Mapping[str, object], str], Awaitable[str]]

NO_QUESTION = "não tenho pergunta em aberto"
ANSWER_WITHIN = timedelta(minutes=15)
UNDELIVERED_KEPT = timedelta(hours=24)
_STATE = "questions"


@dataclass(frozen=True, slots=True)
class Question:
    id: str  # the reminder that says it has the same one
    text: str
    options: tuple[str, ...]


def _question(qid: str, entry: Mapping[str, object]) -> Question:
    return Question(qid, str(entry["text"]), tuple(cast("list[str]", entry["options"])))


def _entry(
    kind: str, question: Question, data: Mapping[str, object], now: datetime
) -> dict[str, object]:
    return {
        "kind": kind,
        "text": question.text,
        "options": list(question.options),
        "data": dict(data),
        "asked": now.isoformat(),
    }


def _alive(entry: Mapping[str, object], now: datetime) -> bool:
    delivered = entry.get("delivered")
    if isinstance(delivered, str):
        return now - datetime.fromisoformat(delivered) < ANSWER_WITHIN
    return now - datetime.fromisoformat(cast("str", entry["asked"])) <= UNDELIVERED_KEPT


class Questions:
    """Stored questions; only one delivered less than 15 minutes ago can be answered."""

    def __init__(
        self,
        state: StatePort,
        clock: Callable[[], datetime],
        *,
        forget: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        """`forget` drops the reminder that was going to say a question."""
        self._state = state
        self._clock = clock
        self._forget = forget
        self._handlers: dict[str, Handler] = {}
        self._lock = asyncio.Lock()
        # apart from the state lock: a handler may ask, and a delivery must not wait for it
        self._answering = asyncio.Lock()

    def register(self, kind: str, handler: Handler) -> None:
        """At boot, by the code that owns the kind: questions survive a restart."""
        self._handlers[kind] = handler

    async def ask(self, kind: str, question: Question, data: Mapping[str, object]) -> None:
        """Call before storing the reminder that says it: its ack must find the question."""
        entry = _entry(kind, question, data, self._clock())
        await self._change(lambda items: items.update({question.id: entry}))

    async def ask_now(self, kind: str, question: Question, data: Mapping[str, object]) -> None:
        """A question said in the conversation itself: heard already, and the only one open."""
        now = self._clock()
        entry = _entry(kind, question, data, now) | {"delivered": now.isoformat()}
        replaced: list[str] = []

        def only(items: dict[str, dict[str, object]]) -> None:
            replaced.extend(i for i in items if i != question.id)
            items.clear()
            items[question.id] = entry

        await self._change(only)
        if self._forget is not None:
            for reminder_id in replaced:  # nobody may hear a question that no longer exists
                await self._forget(reminder_id)

    async def delivered(self, reminder_id: str) -> None:
        """Start the 15 minutes; an id that asked nothing is ignored."""
        now = self._clock().isoformat()

        def start(items: dict[str, dict[str, object]]) -> None:
            entry = items.get(reminder_id)
            if entry is None or "delivered" in entry:
                return
            for other in [i for i, e in items.items() if "delivered" in e]:
                del items[other]
            entry["delivered"] = now

        if reminder_id in await self._items():
            await self._change(start)

    async def pending(self) -> Question | None:
        current = await self._current()
        return None if current is None else _question(*current)

    async def answer(self, option: str) -> str:
        async with self._answering:
            current = await self._current()
            if current is None:
                return NO_QUESTION
            qid, entry = current
            question = _question(qid, entry)
            wanted = option.strip().casefold()
            chosen = next((o for o in question.options if o.casefold() == wanted), None)
            if chosen is None:
                raise ToolArgumentError(f"responda com uma destas: {', '.join(question.options)}")
            handler = self._handlers[str(entry["kind"])]
            reply = await handler(cast("dict[str, object]", entry["data"]), chosen)
            await self._change(lambda items: items.pop(qid, None))
            return reply

    async def _current(self) -> tuple[str, dict[str, object]] | None:
        """The delivered question still open; one nobody can handle is dropped here."""
        now = self._clock()
        open_ones = [
            (qid, entry)
            for qid, entry in (await self._items()).items()
            if "delivered" in entry and _alive(entry, now)
        ]
        if not open_ones:
            return None
        qid, entry = open_ones[-1]
        if entry["kind"] not in self._handlers:
            await self._change(lambda items: items.pop(qid, None))
            return None
        return qid, entry

    async def _items(self) -> dict[str, dict[str, object]]:
        data = await self._state.read(_STATE)
        return cast("dict[str, dict[str, object]]", data.get("items", {}))

    async def _change(self, change: Callable[[dict[str, dict[str, object]]], object]) -> None:
        async with self._lock:
            items = await self._items()
            change(items)
            now = self._clock()
            kept = {i: e for i, e in items.items() if _alive(e, now)}
            await self._state.write(_STATE, {"items": kept})
