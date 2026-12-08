# Plan 02 — Long-term memory about the owner

Goal: Byte remembers durable facts and preferences ("prefiro o ar em 23", "minha mãe se chama
Ana", "academia é segunda, quarta e sexta") across conversations and uses them without being
told again.

## Behaviour
- Facts live in `BYTE_MEMORY_PATH` (default `data/memory.json`): list of
  `{"id", "text", "created_at"}`. Atomic writes, asyncio lock.
- Facts are injected into the system prompt of chat AND live as one line:
  `Memória do dono: fato1; fato2; ...` — newest first, capped at `BYTE_MEMORY_PROMPT_CHARS`
  (default 1500). No extra model call, no retrieval round-trip.
- Refuse to store secrets: reject text containing a password/token-like word (`senha`,
  `password`, `token`, `pin`, `cvv`) or a run of 12+ digits (card numbers); the tool answers
  `não guardo senhas nem números de cartão`.
- Deduplicate: a fact equal to an existing one (normalized, `matches`) is not stored twice;
  a new fact on the same subject is the model's job (it calls `forget` then `remember`).

## Tools (segment `agenda`, always registered)
- `remember(text)` — stores one short fact (<= 200 chars); result `"guardado"`.
- `forget(text)` — removes the matching fact; ambiguous → list candidates; result `"esquecido: ..."`.
- `list_memories()` — returns all facts (for "o que você sabe sobre mim").

## Shape
- `domain/memory.py`: `MemoryFact` frozen dataclass; pure `memory_line(facts, max_chars)` and
  `looks_secret(text)` helpers.
- `ports/memory.py`: `MemoryStorePort` (`all`, `put`, `remove`).
- `adapters/files/json_memory_store.py`, `adapters/memory/in_memory_memory_store.py`, shared
  contract suite.
- `ProcessChatMessage` and `RunLiveSession` take the store (optional, default none) and append
  the memory line after `now_line` when building the system prompt. Wire in `api/deps.py`.
- Prompt: one sentence: when the owner states a durable preference or personal fact, call
  `remember` with it in third person, short; use the memory to personalise answers.

## Panel / API
- `GET /api/v1/memories` → `{"memories": [{"id","text","created_at"}]}`;
  `DELETE /api/v1/memories/{id}` → 204. Panel: small "Memória" list with delete buttons.

## Tests
Helpers (cap, ordering, secret detection); contract suite; tools; chat and live prompt include
the memory line (use `ScriptedChatModel` / `ScriptedLiveSession` to capture the system prompt);
routes.
