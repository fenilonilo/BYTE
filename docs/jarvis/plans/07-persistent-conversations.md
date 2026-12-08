# Plan 07 — Conversations that survive restarts

Goal: chat history (and live transcripts saved under the same conversation id) is no longer
lost when the server restarts or the container is rebuilt.

## Behaviour
- `JsonConversationStore` implementing `ConversationStorePort`, file `BYTE_CONVERSATIONS_PATH`
  (default `data/conversations.json`; empty string = in-memory as before).
- Same limits as the in-memory store: keep the last `max(history_limit, 50)` messages per
  conversation and at most `BYTE_MAX_CONVERSATIONS` conversations (LRU by last append).
- `append` stays atomic: asyncio lock + write to tmp + `replace`. Writes are debounced (at most
  one write per second, flushed on shutdown via an `aclose()` called from the lifespan) so a
  voice session does not rewrite the file per utterance.
- Load once at first use; a corrupt file is renamed `*.corrupt-<ts>` and the store starts
  empty (logged), never blocks boot.
- File permissions 0600 (it holds personal conversations). The `data/` volume already persists
  in `docker-compose.yml`; verify and note.

## Shape
- `adapters/files/json_conversation_store.py`; serialize `domain` `Message` (check all fields,
  including tool calls) with explicit to/from dict functions.
- Run the existing conversation store contract tests against both adapters (parametrize).
- `api/deps.get_store` chooses the adapter; `main.py` lifespan flushes it on shutdown.

## Tests
Round trip of every message shape; LRU eviction; per-conversation cap; corrupt file recovery;
debounce + flush; permissions.
