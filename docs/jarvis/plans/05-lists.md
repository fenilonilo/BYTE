# Plan 05 — Shopping and to-do lists on Google Tasks

Goal: "adiciona leite e café na lista de compras", "o que tem na lista de compras", "risca o
leite". Google Tasks is the system of record, so the owner also edits the lists from the phone.

## Behaviour
- Lists are Google Tasks task lists, addressed by title (accent/case-insensitive match with
  `application/tools/args.matches`). Unknown list → error that names the existing lists. The
  model never sees ids.
- `add_to_list(list, items)` — `items` is one string with items separated by commas or " e "
  (split in code); adds them all in one call; skips items already open on the list.
- `show_list(list)` — open items, `", "` joined, or `lista vazia`.
- `check_off(list, items)` — completes matching open items (same splitting); reports which were
  not found.
- `show_lists()` — list titles.
- No confirmation needed (reversible from the phone).

## Shape
- `domain/lists.py`: `ListItem(id, title, done)` + pure `split_items(text)`.
- `ports/lists.py`: `TaskListsPort` (`lists()`, `items(list_title)`, `add(list_title, title)`,
  `complete(list_title, item_id)`).
- `adapters/google/google_tasks.py`: REST over aiohttp like `adapters/google/google_calendar.py`
  (reuse its token refresh approach; same `BYTE_GOOGLE_*` credentials; short timeouts; vendor
  errors wrapped in a `DomainError` subclass). Endpoints: `GET /tasks/v1/users/@me/lists`,
  `GET /tasks/v1/lists/{id}/tasks?showCompleted=false`, `POST .../tasks`, `PATCH .../tasks/{id}`
  with `{"status": "completed"}`.
- `adapters/memory/in_memory_lists.py` (default lists "compras" and "tarefas") and a contract
  suite (memory always; Google with a fake HTTP server or mocked session at the HTTP boundary,
  like `tests/unit/adapters/test_google_calendar.py`).
- `scripts/google_login.py`: add the scope `https://www.googleapis.com/auth/tasks` (owner must
  re-run the login once; say so in the final report and in `.env.example` comment).
- Tools segment: new segment `lists`. Wire in `catalog.py` + `deps.py` (Google adapter when the
  Google credentials exist, memory otherwise).
- Expose a briefing hook: a method or function that returns `"Lista de compras: N itens"` style
  text, so Plan 03's `Briefing(extra=...)` can include it (wire it if `application/briefing.py`
  exists in your tree; otherwise leave the function ready).

## Panel / API
- `GET /api/v1/lists` → `{"lists": [{"title", "items": [{"id","title"}]}]}`;
  `POST /api/v1/lists/{title}/items` `{"items": "leite, café"}`;
  `POST /api/v1/lists/{title}/items/{id}/done`. Panel: a "Listas" section with add box and
  tap-to-check items.

## Tests
`split_items`; contract suite; tools (dedupe, not found, unknown list message); Google adapter
request shapes and error wrapping; routes.
