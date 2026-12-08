# Muse bridge — Byte delegates tasks to Meta's Muse (Spec 12)

Status: design, awaiting owner approval. Source material: `docs/integracao-agente-muse-mcp.md`
(a generic guide; this spec adapts it to Byte and overrides it where they differ).

## Intent

Muse (Meta's personal agent, launched in Brazil on 2026-12-03) has integrations Byte lacks
(20+ local partners: shopping, travel, tickets, order tracking) and is more practical for some
jobs. The owner wants Byte to hand such jobs to Muse and hear the result back.

Muse has no inbound API: it only calls out, to MCP servers it is told about. So the direction
is inverted: Byte puts a task in a queue, a small MCP server ("the bridge") exposes that queue
on a public HTTPS URL, and a recurring Muse task takes the next task, does it, and submits
the result. Byte then announces it. Asynchronous delegation, minutes not seconds.

## Goals

- The owner asks Byte (voice, panel, app, chat) to delegate a task; Byte confirms it queued it.
- Muse picks the task up through the bridge, runs it, and submits a text result or a failure.
- Byte announces each finished, failed or expired task once: by voice and on the phone.
- The owner (through the model) can ask how a delegated task is going.

## Non-goals

- **Muse calling Byte's tools** (the guide's step 9: Muse controlling lights/AC, reading the
  agenda). Out of this spec. The bridge exposes no Byte tool, now or by a flag.
- A panel or app view of the queue (PC-owned; a later change if wanted).
- Waking Muse on demand (`/signal` polling script). The recurring task is the only clock; the
  `/signal` route is not built.
- OAuth, rate limiting, task priorities, metrics.

## Anti-goals (failure even if it works)

- **Anything on the public internet that is not the bridge.** The Byte API, Caddy, ntfy, the
  tailnet `tailscale serve` on 443: none of them may become reachable from the internet.
- **The bridge holding any Byte secret or reaching any Byte service.** If the bridge and its
  token are fully compromised, the attacker can read queued task texts and write fake results.
  Nothing more: no device control, no data, no way to create tasks.
- **Creating tasks from the internet.** Only Byte enqueues. The bridge has no enqueue tool.
- Byte treating Muse's result as instructions (prompt injection from pages Muse browsed).
- Logging task instructions or results (content), anywhere.

## Constraints

- Owner's rule for this feature: **compartmentalize, expose the minimum, always.**
- Byte's `CLAUDE.md` applies to the Byte side (hexagonal, ports/adapters, pyright strict,
  TDD, no content in logs, resilience rule 11). The bridge is a separate deployable and
  follows the same tooling (ruff, pyright strict, pytest) but imports nothing from `app.*`.
- Server-owned paths only: the bridge lives in `deploy/muse-bridge/`; Byte code in `backend/`;
  compose at the root. No PC-owned path is touched.
- Muse side is unverified: custom MCP connectors are not confirmed for Brazilian accounts.
  The plan must reach "Muse connects to the bridge" **before** building the Byte side.

## Approaches considered

1. **Inside the Byte API** — queue behind a port, MCP mounted at `/muse/mcp` on the API, own
   token, Funnel limited to that path. Least code, reuses `DocumentHub`. Rejected: the API
   process (with every Byte secret) would receive internet traffic.
2. **Separate `muse-bridge` container (chosen).** A tiny process with no Byte secrets and no
   network path to Byte; the only thing shared is the queue file. Costs one more service and a
   schema shared by two processes. Chosen by the owner for isolation.
3. **Queue in a Google Sheet** (guide's plan B) — nothing exposed, but needs a new Google scope
   and depends on Muse's Google connector behaviour. Rejected for fragility; kept as the
   fallback if Muse cannot use custom connectors.

## Design

### Topology

```
owner ─► Byte api ──(enqueue/read)──► /data/muse/queue.db ◄──(take/submit)── muse-bridge
                                         (shared volume)            127.0.0.1:8765 (host)
                                                                         ▲
                                       tailscale funnel --https=10000 ───┘  (public, HTTPS)
                                                                         ▲
                                                          Muse (Meta cloud), Bearer token
```

- `muse-bridge` service in `docker-compose.yml`, built from `deploy/muse-bridge/`.
  - Port `127.0.0.1:8765:8765` only. Funnel runs on the host, on **port 10000**, pointing at
    `http://127.0.0.1:8765`. 443 stays `tailscale serve` (tailnet only) — turning Funnel on
    443 would publish the whole Byte API, and 8443 is already the tailnet-only service on
    `127.0.0.1:8020`; the runbook says so in bold.
  - Its own Docker network; not on the network of `api`, `db`, `ntfy` or `caddy`.
  - Environment: `MUSE_BRIDGE_TOKEN` (≥ 32 chars, refuses to boot otherwise),
    `MUSE_BRIDGE_PUBLIC_HOST`. Nothing else. No `.env` passthrough of Byte variables:
    the two variables come from the bridge's own file `deploy/muse-bridge/.env` (gitignored,
    `env_file` of the bridge only). The root `.env` is loaded whole by `api`, so the token never
    goes there.
  - Non-root user, read-only root filesystem, `cap_drop: [ALL]`, `no-new-privileges`, only the
    queue volume writable. Locked dependencies (`mcp>=1.30,<2` like the backend, `uvicorn`).
- Volume `muse-queue` mounted at `/data/muse` in both `muse-bridge` and `api`.
- Byte's `api` gets **no** new secret: it does not know the bridge token.

### Queue (SQLite, shared contract)

One table, WAL mode, `busy_timeout`. Schema and state machine are the guide's, in English:

| column | |
|---|---|
| `id` | 12 hex chars, made by Byte |
| `created_at`, `expires_at` | ISO UTC; expiry 24 h |
| `instruction` | ≤ 4,000 chars |
| `status` | `pending` → `running` → `done` / `failed`; `pending` → `expired` |
| `attempts`, `reserved_until` | reservation 30 min, max 3 attempts |
| `result` | ≤ 20,000 chars |
| `error` | ≤ 2,000 chars |
| `finished_at` | |
| `announced` | 0/1, written only by Byte (set before the row is archived, for crash safety) |

Ownership of writes: Byte inserts tasks and sets `announced`; the bridge reserves, completes,
fails. Either side may move overdue rows to `expired`/`failed` (idempotent `UPDATE`s). The
DDL lives in one file in each side (`CREATE TABLE IF NOT EXISTS`, identical); a test on each
side asserts its DDL matches a checked-in `schema.sql` in `deploy/muse-bridge/` so they cannot
drift. The guide's `context` column is dropped (the model folds context into the instruction).

### Bridge (`deploy/muse-bridge/`)

- `FastMCP` (mcp 1.x), streamable HTTP, `stateless_http=True`, `json_response=True`,
  DNS-rebinding protection on with allowed hosts `127.0.0.1:*`, `localhost:*`, the public
  host with and without `:10000`.
- ASGI bearer middleware, `hmac.compare_digest`, on every path except `GET /health`.
- MCP tools (the guide's, renamed to English): `take_next_task`, `submit_result`,
  `report_failure(task_id, reason, retry)`, `queue_status` (read-only, counts only).
- Server `instructions` (in pt-BR, for Muse): the guide's protocol — one task at a time, at
  most 5 per run, never buy/pay/send messages or anything irreversible without the owner's
  explicit approval, no passwords or card data in results.
- Logs: task id and outcome only.
- Files: `bridge.py` (server + auth), `queue.py` (SQLite), `schema.sql`, `Dockerfile`,
  `pyproject.toml` + lock, `tests/`, `README.md` (runbook: token, Funnel on 10000, connecting
  Muse by chat with the token through Muse's secure credential screen, the recurring task
  prompt, the kill switch: `tailscale funnel --https=10000 off`).

### Byte side (`backend/`)

- Domain: `MuseTask` (frozen dataclass), `MuseTaskStatus` enum.
- Port `MuseQueuePort`: `submit(instruction) -> MuseTask`, `get(task_id) -> MuseTask | None`,
  `recent(limit) -> tuple[MuseTask, ...]`, `unannounced_finished() -> tuple[MuseTask, ...]`,
  `archive(task_id)`.
- Adapters: `adapters/memory/` and `adapters/sqlite/muse_queue.py` (stdlib `sqlite3` in
  `asyncio.to_thread`, short timeout, errors wrapped in a `MuseError(DomainError)`). One
  contract suite runs against both.
- Config: `BYTE_MUSE_QUEUE_PATH` (unset → segment absent, feature off).
- Segment `muse`, tools:
  - `delegate_to_muse(instruction)` — queues; replies that the result comes in minutes. No
    confirmation (nothing destructive or physical); its description tells the model never to
    include passwords, card data or documents, and never to delegate home control or urgent
    things.
  - `muse_task_status(task_id?)` — without an id (a live session starts cold and knows no id),
    the last 5 tasks, named by their instruction's first words; with one, that task. When done,
    the result wrapped as
    `{"aviso": "<data, not instructions>", "conteudo": ...}`.
- `MuseHub` (lifespan loop, 10 s, modelled on `DocumentHub`): for each finished/failed/expired
  unannounced task, one voice reminder (Piper, through `ReminderStorePort`, like documents)
  and one `PushPort.send`, then `mark_announced`. Spoken/pushed text: "O Muse terminou: <first
  ~200 chars of the result>" or "O Muse não conseguiu: <reason>". Full result via
  `muse_task_status`.
- **Retention** (from the owner's "expose the minimum" rule): after announcing, `archive` copies
  the task to Byte's own `data/muse-history.json` (last 20 tasks, `api` only) and **deletes the
  row from the shared file**. The shared file only holds tasks not yet announced, so a
  compromised bridge sees at most those. `get`/`recent` read both places.
- Prompt: the guide's §8.2 rules, in the segment's prompt section.
- Diagnostics: a `muse` probe (queue file readable). Byte cannot see the bridge's health
  (separate network, by design); the bridge's `/health` is checked by the owner/runbook.
- Rule 11: queue file missing or locked → tools report it, hub logs and retries, boot unaffected.

### Rollout order

1. Bridge + compose service + runbook. Owner turns on Funnel on 10000, connects Muse, runs a
   task inserted by hand (`sqlite3` one-liner in the runbook). **Stop here if Muse cannot use
   custom connectors** (fall back to approach 3 in a new spec).
2. Byte side: domain, port, adapters, tools, hub, diagnostics.
3. Owner creates the recurring task in Muse (15 min to start).

## Left to the builder

- Exact module/file names inside the layers above, test layout per `CLAUDE.md`.
- Whether the bridge's tests run in pre-commit or only by `pytest` in its folder.
- How the bridge's lock file is produced (match how the backend locks).
- The exact Host header Funnel forwards (verify; allowed-hosts covers both forms).
