from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections import OrderedDict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from app.domain.entities import Message
from app.ports.conversation_store import ConversationStorePort

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from pathlib import Path

    from app.ports.logger import LoggerPort


def encode_message(m: Message) -> dict[str, str]:
    return {"id": m.id, "role": m.role, "content": m.content, "timestamp": m.timestamp.isoformat()}


def decode_message(raw: dict[str, Any]) -> Message:
    return Message(
        id=raw["id"],
        role=raw["role"],
        content=raw["content"],
        timestamp=datetime.fromisoformat(raw["timestamp"]),
    )


class JsonConversationStore(ConversationStorePort):
    """In-memory LRU store mirrored to one 0600 JSON file, written at most once per interval."""

    # ponytail: whole file rewritten per flush, fine for 50 short conversations; Postgres later

    def __init__(  # noqa: PLR0917
        self,
        path: Path,
        max_conversations: int = 50,
        max_messages: int = 50,
        logger: LoggerPort | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        debounce_seconds: float = 1.0,
    ) -> None:
        self._path = path
        self._max = max_conversations
        self._max_messages = max_messages
        self._logger = logger
        self._sleep = sleep
        self._debounce = debounce_seconds
        self._lock = asyncio.Lock()
        self._data: OrderedDict[str, list[Message]] | None = None
        self._dirty = False
        self._flusher: asyncio.Task[None] | None = None

    def _load(self) -> OrderedDict[str, list[Message]]:
        if self._data is not None:
            return self._data
        data: OrderedDict[str, list[Message]] = OrderedDict()
        try:
            if self._path.exists():
                raw: dict[str, list[dict[str, Any]]] = json.loads(
                    self._path.read_text(encoding="utf-8")
                )
                for cid, items in raw.items():
                    data[cid] = [decode_message(i) for i in items]
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            # a bad file must not stop the boot; set it aside so nothing is lost
            data.clear()
            corrupt = self._path.with_name(f"{self._path.name}.corrupt-{int(time.time())}")
            with contextlib.suppress(OSError):
                self._path.replace(corrupt)
            if self._logger is not None:
                self._logger.warning("conversations_file_corrupt")
        self._data = data
        return data

    async def recent(self, conversation_id: str, limit: int) -> tuple[Message, ...]:
        async with self._lock:
            data = self._load()
            messages = data.get(conversation_id)
            if messages is None:
                return ()
            data.move_to_end(conversation_id)
            return tuple(messages[-limit:])

    async def append(self, conversation_id: str, messages: Sequence[Message]) -> None:
        async with self._lock:
            data = self._load()
            items = data.setdefault(conversation_id, [])
            items.extend(messages)
            del items[: -self._max_messages]
            data.move_to_end(conversation_id)
            while len(data) > self._max:
                data.popitem(last=False)
            self._dirty = True
            if self._flusher is None or self._flusher.done():
                self._flusher = asyncio.create_task(self._debounced_flush())

    async def aclose(self) -> None:
        """Write anything still waiting for the debounce."""
        flusher = self._flusher
        if flusher is not None and not flusher.done():
            flusher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await flusher
        await self._flush()

    async def _debounced_flush(self) -> None:
        await self._sleep(self._debounce)
        await self._flush()

    async def _flush(self) -> None:
        async with self._lock:
            if not self._dirty or self._data is None:
                return
            text = json.dumps(
                {cid: [encode_message(m) for m in ms] for cid, ms in self._data.items()},
                ensure_ascii=False,
            )
            self._dirty = False
            try:
                await asyncio.to_thread(self._write, text)
            except OSError:
                self._dirty = True  # retried on the next append or at shutdown
                if self._logger is not None:
                    self._logger.warning("conversations_write_failed")

    def _write(self, text: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, self._path)
