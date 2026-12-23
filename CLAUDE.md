# Byte — Personal Assistant Backend

> Auto-loaded project guidelines. Read before any code change.
> Target design: `docs/superpowers/specs/2026-10-05-personal-agent-chat-live-design.md`
> (Spec 1). Where this file and the code disagree, **Current state** says which
> side is ahead.

> **Owner override (2026-12-04):** the rules below are defaults, not blockers; the owner may
> trade any of them for a useful feature. Hard constraint: Byte runs on the home server and stays
> reachable over Tailscale. JARVIS upgrades: `docs/jarvis/ROADMAP.md`, `docs/jarvis/FEATURES.md`.

## Ambientes (owner's rule — check before every change)

Byte has four parts, each owned by one machine. A part is created, edited and deleted **only**
in a session running on its owner. Before changing a file, check which machine this session runs
on (Windows = PC, Linux = server) and who owns the path. Not yours: stop and say which machine
must do it; never work around it through the shell.

| Part | Path | Owner |
|---|---|---|
| API | `backend/`, `deploy/`, `docker-compose.yml`, `.env.example` | server |
| Frontend (panel + its Docker image) | `frontend/` | PC |
| App (native mirror of the panel) | `app/` | PC |
| Speech service | `voice/` | server |
| ESP32-S3 body firmware (built here in Docker) | `firmware/` | server |
| ↳ wake word training and the trained model | `voice/training/`, `voice/models/` | PC (GPU) |
| Shared | `docs/`, `CLAUDE.md`, `README.md`, `.claude/`, `.pre-commit-config.yaml`, root notes | either |

Enforced by `.claude/hooks/env_guard.py`: a `PreToolUse` hook (blocks Edit/Write) and the
`env-guard` pre-commit hook (blocks a commit staging the other machine's files). Its `OWNERS`
table is the source of truth; change this table and that one together. Both machines share one
repo (`fenilonilo/BYTE`): PC `D:/Projetos/Byte/BYTE`, server `/home/master/byte`. Pull before
work; the paths are disjoint, so the two sides do not conflict.

## What this is

A JARVIS-style personal assistant, running as a **headless backend** in Docker
on a home server. It controls smart-home devices, manages a calendar, and
tracks monthly expenses — through chat or by voice.

One agent, two modes:

- **chat** — a text message in, a text reply out (`POST /messages`).
- **live** — a spoken conversation over a WebSocket (`WS /live`); the agent
  executes tools while it talks.

The live client is a **custom ESP32-S3 device**: wake word locally, audio
streamed to this server. The ESP32 is one client of a plain WebSocket protocol;
a terminal script is another. Any application can use the HTTP API.

**One owner, one person, one household.** Not a product, not multi-tenant.

**In scope:** chat, live voice, tool execution, device control, calendar,
expenses, proactive reminders and alarms.

**Explicitly out of scope — reject on sight:**

- Any TUI or desktop client. The GUIs in scope are the static control panel in `frontend/` and
  its native mirror, the owner's Android app in `app/android/` (below).
- Computer vision, screen capture, OCR, image pipelines. Home cameras are in scope only as
  on-demand snapshots and a live view the owner asks for, shown as-is: never analysed.
- Chat-channel adapters (WhatsApp, Telegram, Email).
- Multi-tenancy, user accounts, roles. One owner.

Voice is not a GUI. Audio endpoints belong here.

**Web control panel (`frontend/`)** — one static page (HTML/CSS/vanilla JS, no build step,
no framework). It runs on the owner's other devices, never on the server (on the PC its own
image serves it: `cd frontend && docker compose up -d --build` → `http://localhost:8080`). The server address is fixed in `frontend/config.js`.
The owner pastes `BYTE_API_TOKEN` once per device; the panel trades it for a device session
(Spec 8: refresh token in `localStorage`, 1 h access tokens in memory) and never stores the
master token or puts any token in a URL. The API allows
any CORS origin because the token, never a cookie, is the guard. It shows the agent as the Fe-56 iron atom (`atom.js`: real DFT electron cloud, nucleus = "FELIPE" in binary; thinking dives the camera into the nucleus) and gives direct
control of lights, climate, music, agenda and expenses (plus home-camera snapshots and the live view) through the same `ToolRunner` +
confirmation rules as chat — no logic or credentials in the browser. Contract:
`docs/web-api-contract.md`.

**Android app (`app/android/`)** — native Kotlin/Compose client + Glance home-screen widget, by the
owner's call. Reaches the server only over Tailscale (`tailscale serve` → `https://<host>.ts.net`,
public cert, system CAs only, no cleartext). Same API and device sessions as the panel: master
token typed once, refresh token sealed by an Android Keystore key, access tokens in memory,
biometric/screen-lock gate, `FLAG_SECURE`. No logic or credentials beyond that; confirmations
come from the server. No terminal, Lynus or wake word. Build and setup: `app/android/README.md`.

## Tools and segments

There is **one agent with all tools**. No sub-agents, no Team, no routing hop.
The one exception, by the owner's rule, is **Lynus** (Spec 5, below): a separate agent on
Google's coding model that drives Claude Code on its own. Byte only hands it a project and a task.

A **segment** is a named group of tools, used only as an optional per-request
filter (`segment` omitted or `auto` = all tools; unknown segment = `404`).

| Segment | Tools talk to | Via port |
|---|---|---|
| `home` | Lights (Tuya, local network) and the air conditioner (LG ThinQ); "only my voice wakes you" on the server's voice client (`set_owner_filter`); the owner's recorded message on the house speaker (`POST /speaker/message`) and `find_phone` (urgent push, link `ring`) | `LightPort`, `ClimatePort`, `OwnerFilter`, `PushPort` |
| `music` | Spotify playback on a Spotify Connect device | `MusicPort` |
| `agenda` | Events (Google Calendar), reminders and alarms, named by title (never by id), and the owner's routine (`BYTE_ROUTINE_PATH`, indexed with the project docs, searched by `search_routine`), and what Byte says on its own (`quiet`: "fica quieto hoje", "pode falar", "menos disso"), and the answer to what Byte asked (`answer_question`), and the national and taught local holidays (`holidays`), and what the owner should know now (`anything_to_know`), and pushing today's remaining tasks back after a confirmation (`shift_today`), and focus mode (`focus`: holds what Byte would say on its own, runs the scene "foco"), and the owner's diary (`write_diary`, only when asked; private monthly files in `BYTE_DIARY_DIR`, never logged, prompted or indexed) | `CalendarPort`, `ReminderStorePort`, `StatePort`, `HolidayPort`, `DiaryPort` |
| `finance` | Expenses, income, bills and cards (FinFlow over MCP) | `ExpensesPort` |
| `weather` | Current weather and forecast for the home city, any city or `"aqui"`; where the owner's phone is (`where_am_i`, reported by the Android app only while open, kept in memory) | `WeatherPort`, `PhoneLocation` |
| `cameras` | Still JPEG from a named home camera (ONVIF snapshot over HTTP), shown in the panel; the model never sees the image (`camera_snapshot`, `BYTE_CAMERAS`). Live WebRTC view through the go2rtc sidecar (`open_camera_live`, `close_camera_live`, `BYTE_GO2RTC_URL`) and PTZ (`move_camera`, ONVIF) | `CameraPort`, `LiveVideoPort` |
| `lists` | Shopping and to-do lists by title (Google Tasks, editable from the phone), and every order the owner waits for (`track_parcel`, `list_parcels`): typed codes and links, store e-mails, the phone's store notices | `TaskListsPort`, `ParcelStorePort`, `ParcelSourcePort`, `ParcelLinkPort` |
| `health` | The owner's exam results, read-only (Saúde app, `docker-compose.saude.yml`) | `HealthPort` |
| `projects` | Owner's programming projects: RAG over their `CLAUDE.md`; open/close `claude` in the panel terminal; hand a task to Lynus (`start_lynus`, `lynus_status`); write a document with Claude Code (`create_document`) | `KnowledgeStorePort`, `EmbedderPort`, `DocumentSourcePort`, `ProjectTerminalPort`, `DocumentStorePort` |
| `muse` | Tasks delegated to Meta's Muse (`delegate_to_muse`, `muse_task_status`); Muse picks them up through the separate `muse-bridge` container and Byte announces the result by voice and phone | `MuseQueuePort` |

**Adding a tool:**

1. Write the `Tool` (ABC) under `application/tools/`. It calls a port, never an SDK.
2. If it needs a new capability from the world, add a port and an adapter.
3. Register it in `api/deps.py` under its segment.
4. Mark `requires_confirmation` if it is destructive or physical.
5. Test the tool's behavior with the in-memory adapter; the real adapter must
   pass the same port contract suite.

A tool receives a **device name or logical key**, never a raw device id or
spreadsheet id from the model. The adapter validates it against the configured
list.

`Tool` is application code, not a port. Ports are the seams to the outside
world: the model provider, the live session, the home, the calendar, the
expense sheet, the conversation store, the logger.

## Chat and live

```
chat:  POST /messages → ProcessChatMessage → ChatModelPort ⇄ ToolRunner → reply
live:  WS /live ⇄ RunLiveSession ⇄ LiveSessionPort ⇄ ToolRunner
```

- Both modes share the `Registry[Tool]`, `ToolRunner` and confirmation rules.
- **Audio is opaque `bytes`** to `application/`: relayed between the socket and
  the live-session port, never decoded, transcribed or transformed there. The
  vendor (speech-to-speech, or STT/LLM/TTS) lives in the adapter.
- Tools execute **server-side**. The provider chooses which tool to call; it
  never holds credentials.
- Live audio contract: PCM16 mono 24 kHz, binary frames. The firmware upsamples
  16 → 24 kHz and must use echo cancellation (or mute the mic while playing).
  Full protocol in the spec.
- Transcripts are saved under the same `conversation_id`, so chat can continue
  a spoken conversation. A live session starts cold (no stored history loaded).
- The owner's `data/persona.md` (`BYTE_PERSONA_PATH`, 600 characters, read again when it changes)
  sets the tone only; it sits between the identity and the rules of the prompt, chat and live, not
  Lynus. Fixed replies vary through `domain/phrases.py`; never vary confirmations, warnings,
  errors or lines that carry data.

## Integrations

| Target | Via | Notes |
|---|---|---|
| Model provider | OpenAI (chat + Realtime) or Gemini (chat + Live) behind `ChatModelPort` / `LiveSessionPort` | Gemini adds its built-in Google Search (web search runs on Google's side, not a `Tool`, no credentials). OpenAI has no web search yet. |
| Tuya | `tinytuya` over the local network (device id, address, local key) | Lights are physical. Keys come from the environment. |
| LG ThinQ | ThinQ Connect personal access token | The air conditioner. |
| Spotify | Web API with a refresh token (Premium) | Playback on a Connect device; `scripts/spotify_login.py` gets the token. |
| Google Calendar | OAuth 2.0 refresh token, REST over aiohttp | Google is the system of record, not our DB. `scripts/google_login.py` gets the token. |
| Piper | Local TTS (`piper-tts`, CPU, pt-BR voice in `models/`) behind `SpeechPort` | Speaks reminders. No network, no tokens. |
| Gemini TTS (off by default) | Interactions API behind `SpeechPort` (`BYTE_GEMINI_TTS_MODEL`, voice `BYTE_GEMINI_VOICE`) | Reminders in the live voice. The reminder's text goes to Google (`store=False`). `scripts/voice_samples.py` writes samples. |
| FinFlow | MCP (streamable HTTP, bearer `BYTE_FINFLOW_MCP_TOKEN`), `docker-compose.finflow.yml` | The owner's finance app on the same server holds the money truth. |
| Open-Meteo | HTTPS over aiohttp, no key | Weather and city geocoding. Home city from `BYTE_WEATHER_HOME`. |
| BrasilAPI | HTTPS over aiohttp, no key | National holidays, fetched once per year and cached in `BYTE_STATE_DIR`; local ones are taught by voice. |
| PacoteVício | HTTPS over aiohttp, free API key (`BYTE_PACOTEVICIO_KEY`) | Follows tracking codes (Spec 16); only the code leaves the house. Budget kept in the state: 30 requests a day, 950 in 30 days. Its credit must show on every screen with parcels. |
| Public tracking pages | HTTPS over aiohttp, no key; every address checked and pinned (`adapters/web/public_page.py`) | The chat model reads the text with no tools; 3 h per link, 10 links, 20 calls a day. |
| Gmail (store order e-mails) | REST over aiohttp, a second OAuth login with the calendar's client, scope `gmail.readonly` only (`BYTE_GMAIL_REFRESH_TOKEN`, `scripts/gmail_login.py`) | Amazon, Mercado Livre and Magalu only, sender checked by DKIM; parsed in memory, body dropped, no model. Parsers written without a real message. |
| Android store notices | The app posts title and text to `POST /parcels/notification` | Same three stores; parsed in memory, never stored or logged, no model. Without an order number only a listed parcel changes. Patterns written without a real notice. |
| Claude Code (documents) | Host worker `deploy/docs-worker/` (user `byte-docs`) runs `claude -p --model opus` on the owner's subscription, `docker-compose.docs.yml` | `create_document` (Spec 9). Byte drops the job; the worker writes HTML + PDF (Playwright) under `BYTE_DOCS_DIR`; Byte announces (voice + ntfy + panel). Confined: `dontAsk` + scoped `Edit(./**)`, no Read/Bash, `@`→`＠`. |
| Notion | REST over aiohttp, internal integration token (`BYTE_NOTION_TOKEN`) | Reads, and writes Tasks status/edits/new tasks (Plan 11: check-in by voice or panel). Every `BYTE_NOTION_SYNC_HOURS` the Rotina page and this + next week of Tasks are copied to `rotina-notion.md`, indexed with the routine. No model call. |
| Meta Muse | Separate `muse-bridge` container (`deploy/muse-bridge/`, `docker-compose.muse.yml`, Spec 12), MCP over Tailscale Funnel on port 10000 only; queue is a SQLite file on the shared `muse-queue` volume | Bridge holds no Byte secret and sits on its own Docker network. Only Byte enqueues. |

**Every integration is a driven adapter behind a port.** A vendor SDK type never
crosses the port boundary. Vendor errors are wrapped in a `DomainError`
subclass before they leave the adapter. The OpenAI SDK appears in
`adapters/openai/` and nowhere else; Tuya and Google SDKs in their own adapter
packages and nowhere else.

Google holds the truth for calendar and expenses so they stay editable from a
phone. A cache is never treated as the source of truth.

## Proactive reminders and alarms

Spec 3 (`docs/superpowers/specs/2026-10-21-calendar-reminders-design.md`). Byte speaks
first, and **firing never calls the model**: the model only creates a reminder through
`create_reminder`. `ReminderHub` (a 5 s loop in the lifespan) pushes due reminders, with
speech (Piper; with `BYTE_SPEECH_PROVIDER=gemini` the live conversation's voice, cached 7 days,
Piper when it fails or takes over 4 s, and for alarms never the network), over
`WS /ws/notifications`, each one a single frame under one minute; a reminder leaves `ReminderStorePort` (a JSON
file) only when the device acks. Nothing connected → it waits and is spoken on reconnect,
never silently dropped. Calendar events get a warning 10 minutes before, recomputed from
Google every 5 min and expired at the event's start. An alarm rings on the device until the
local wake word stops it — no live session, no tokens. The model gets the current time as
one `Agora:` line in its prompt. WebSocket, not MQTT, until a real limit is hit.

## Lynus (Spec 5)

`docs/superpowers/specs/2026-10-24-claude-code-remote-design.md`. In the panel the owner
switches the chat to Lynus; Byte asks for the project and a short task and calls `start_lynus`;
Lynus (`application/lynus.py`, `BYTE_LYNUS_MODEL`) opens a fresh `claude` with
`--permission-mode default`, deepens the task with the owner, then works alone: it types
prompts into the PTY, reads each turn's last message (`Stop` hook), reads project files to
check specs and plans, and calls `finish`. Claude Code's `PermissionRequest`/`Stop` hooks reach
`POST /claude/hooks` (`ClaudeBridge`) with a per-session token that is not the owner's. **While
Lynus works, every permission request is allowed in code — owner's rule, not a bug.** Bounds:
explicit start for one project, stop button, turn budget and turn timeout, Byte's secrets kept
out of the child's environment.

## Safety and security

This service controls physical devices in a home and reads personal financial
data. Hard requirements, not polish:

- **Authentication**: every route except `GET /health`, `/auth/refresh` and `/auth/logout`, and
  the WebSockets, require `Authorization: Bearer <token>`: the master token, or an access token
  from a device session (`/auth/login` takes the master token only; refresh grants are stored
  as SHA-256 hashes in `data/devices.json`, access tokens only in memory). `BYTE_API_TOKEN` is at least 32 characters;
  the app refuses to boot otherwise. Compare with `hmac.compare_digest`. Never
  put the token in a query string.
- **Network**: `docker-compose.yml` binds to `127.0.0.1` by default. Only Caddy is ever
  published: LAN exposure is opt-in through `BYTE_PUBLISH_HOST=<LAN IP>`, over HTTPS
  (`tls internal`, devices trust or pin Caddy's root). The API port stays on host loopback
  for the voice client on the same machine. Exposure beyond the LAN (a real domain in
  `BYTE_SITE`) is the owner's call, never a code default.
  Tailscale Funnel on port 10000 to the Muse bridge (`127.0.0.1:8765`) is the owner-approved
  public exception; never Funnel 443 (Byte API) or 8443.
- **Never commit credentials.** Keys and OAuth tokens come from the environment
  or encrypted storage. `.env` is gitignored; `.env.example` holds names with
  empty values only.
- **Never log secrets, tool arguments, transcripts or message content.** Log ids,
  tool names, durations and status through `LoggerPort`.
- **Destructive or physical actions confirm in code, not in the prompt.** A tool
  with `requires_confirmation` does not run when called: `ToolRunner` stores one
  pending action per conversation. It executes only through the argument-free
  `confirm_action()`, and only if the **very next user utterance** after the
  request is affirmative (`is_affirmative`, whole-word pt-BR matcher, deny list
  wins). Any other utterance drops the pending action. 60 s expiry. An agent
  must not learn that it can act first and apologise later. (This rule governs Byte's tools.
  Inside a Lynus task, Claude Code's own permission requests are approved by Lynus, by the
  owner's rule — see **Lynus**.) Today only `delete_event`
  and `add_expense` ask; switching lights or the air conditioner on or off runs at once
  (owner's call). With a single configured lamp or air conditioner, `set_light` /
  `set_climate` target it whatever name the model says; adjusting a stopped air conditioner
  turns it on. The model only plays a `uri` that a search or the playlists returned.
- **Bound the blast radius of tools.** A tool addresses a known device list or
  the configured spreadsheet, never an id the model names.
- **Tools are idempotent**, and execution is shielded from cancellation: a
  timeout reports `estado desconhecido`, never success or failure.

## Architecture

**Hexagonal (Ports & Adapters).** The model provider, the smart-home vendor,
Google, and the datastore are all swappable behind ports.

```
backend/app/          # frontend/ = panel, app/ = native app, voice/ = speech service, deploy/ = Caddyfile
├── domain/          # Pure Python. Zero external deps. dataclasses + pure functions.
├── ports/           # ABCs. Contracts to the outside world.
├── application/     # Use cases, ToolRunner, PendingActionStore, Registry, tools/.
├── adapters/        # Concrete implementations (driven side).
│   ├── openai/      # ChatModelPort + LiveSessionPort
│   ├── memory/      # Home, Calendar, Expenses, ConversationStore (in-memory)
│   └── logging/
├── api/             # Driving adapter (FastAPI). Pydantic DTOs live here.
└── config.py        # pydantic-settings
```

**Dependency rule:** arrows point inward.

| Layer | May import |
|---|---|
| `domain/` | stdlib only |
| `ports/` | `domain/` + stdlib |
| `application/` | `domain/`, `ports/`, stdlib |
| `adapters/` | everything except `api/` |
| `api/` | everything |

Singletons (`PendingActionStore`, conversation store, `Registry[Tool]`) are built
once through `lru_cache` in `api/deps.py`. Use cases are built per request and
hold no state. Time-dependent code receives an injected monotonic clock.

## Persistence

**Project knowledge (Spec 4)** lives in Postgres 16 + pgvector (`BYTE_DATABASE_URL`,
SQLAlchemy asyncio + Alembic, `migrations/`, run at boot), or in memory when unset. Embeddings
are local (fastembed, CPU). Spec: `docs/superpowers/specs/2026-10-22-project-knowledge-terminal-design.md`.
`open_project`/`close_project` are `panel_only`: offered and run only when the request or live
start carries `client: "panel"` — routing, not security.

Today the conversation store is in memory: last 20 messages per request context,
max 50 conversations (LRU), lost on restart. `ConversationStorePort.append` is
atomic. Moving it to the same Postgres is a later spec, behind the same port.

Postgres will also store OAuth tokens and pending reminders. It will **not** store calendar events or expenses — Google owns those.

`InMemoryRepository` style adapters stay: unit tests use them. Integration tests
against Postgres use a real Postgres via testcontainers, never a mock.

## API

Prefix `/api/v1`. FastAPI. Everything async.

| Route | Purpose |
|---|---|
| `GET /health` | Liveness. Used by the Docker healthcheck. |
| `POST /auth/login`, `/auth/refresh`, `/auth/logout` | Device sessions (Spec 8): master token once → refresh + 1 h access tokens. |
| `POST /messages` | Text in, text out. `segment` optional. May return `pending_confirmation.summary`. |
| `WS /live` | Spoken conversation. One session at a time; a new connection replaces the old (close code 4000). |
| `WS /ws/terminal` | Panel only: the open project's `claude` PTY (state JSON + binary I/O). One panel; a new one replaces the old (4000). 1008 where no terminal exists. |
| `WS /ws/panel` | Panel only: server pushes `{"type":"weather"}` when the shown city changes, `{"type":"documents"}` whenever a document appears, changes status or is deleted, and `{"type":"camera"}` whenever a snapshot is captured. One panel; a new one replaces the old (4000). |
| `GET /documents`, `GET /documents/{id}/html`, `GET /documents/{id}/pdf`, `DELETE /documents/{id}` | Owner's generated documents (Spec 9); `{"type":"documents"}` pushed on `/ws/panel`. |
| `GET /cameras`, `GET /cameras/{name}/latest.jpg` | Camera names; the latest snapshot as `image/jpeg` (404 for an unknown camera or no frame yet). Spec 10; `{"type":"camera"}` pushed on `/ws/panel`. |
| `GET`/`DELETE /cameras/live`, `POST /cameras/{name}/webrtc`, `/move`, `/stop`, `/snapshot` | Spec 11: the one live view, SDP relay to go2rtc (media on port 8555, owner-approved exception to "only Caddy is published"; go2rtc's API never published), PTZ. `{"type":"camera_live"}` pushed on `/ws/panel`. |
| `GET /status`, `POST /status/attention/clear` | Mood, focus and attention (`lynus`/`claude`/null) for every screen (Spec 15); pushed as `{"type":"status",...}` on `/ws/notifications` (plus `now`, for a device without a clock) and `/ws/panel`. |
| `POST /speaker/message[?now=true]` | Owner's recording (PCM16 mono 24 kHz, 0.3 to 30 s) played once on the linked device; memory only, dropped after 10 min. |
| `GET /diary?days=30`, `DELETE /diary/{id}` | The owner's diary, newest first, at most 200. |
| `GET`/`POST /parcels`, `DELETE /parcels/{id}`, `POST /parcels/refresh`, `POST /parcels/notification` | The owner's orders (Spec 16); refresh at most once a minute; a store's phone notice is always 204 when well formed, 60 an hour. |
| `GET /lynus`, `POST /lynus/messages`, `POST /lynus/stop` | Panel: Lynus's state and conversation; `{"type":"lynus"}` pushed on `/ws/panel`. 503 without terminal or Gemini key. |
| `GET`/`POST /presence` | The owner's phone says `home` or `away`, never coordinates; older than 24 h counts as home. Spec 14. |
| `POST /claude/hooks` | Only the `claude` process Byte runs: Claude Code hooks, per-session bridge token (owner token refused). |
| `WS /ws/notifications` | Proactive pushes: `{"type":"reminder","id","kind"}` + one binary PCM frame (a question adds `"ask":true`); the device replies `{"type":"ack","id"}`. One listener; a new one replaces the old (4000). |

Rules:

- Pydantic models live in `api/schemas.py` and never leak inward.
- Domain errors map to HTTP status in the router: auth 401, validation 422,
  unknown segment 404, `AgentError` 502, other `DomainError` 500 with a generic
  body. Adapters never raise HTTP.
- Input limits: `content` 1–4,000 chars; `conversation_id`
  `^[A-Za-z0-9_-]{1,64}$`.
- Versioned in the path. Breaking a response shape means `/api/v2`.

## Docker

```
docker compose up --build
```

- Spec 7 (`docs/superpowers/specs/2026-11-18-self-hosted-split-design.md`): the server runs
  the back end only. `caddy` owns TLS and proxies everything to `api` (WebSockets too); `api` is
  plain HTTP on host loopback for the voice client; `db` loopback. The panel is not served
  there. Compose and `.env` live at the repo root.
- Loopback by default; LAN exposure only as described in **Safety and security**.
- Config from env (`BYTE_` prefix, **including provider keys**). Settings are
  validated at boot in the FastAPI lifespan; a bad config fails fast.
- The container runs as a non-root user; dependencies are locked.
- `.env.example` is tracked; `.env` is not.
- A service joins compose in the same change that adds the code using it. No
  idle containers.

## Hard rules (do not violate)

1. **`domain/` is Pydantic-free.** `@dataclass(frozen=True, slots=True)`.
   Pydantic is boundary-only (`api/`, `config.py`).
2. **Every port is `ABC` + `@abstractmethod`.** No Protocol classes for ports.
3. **One use case per file** under `application/use_cases/`. Class name = file
   name in PascalCase.
4. **Async-first** for all I/O ports. Domain stays sync.
5. **Type hints mandatory.** `pyright --strict` must pass. No bare `Any`.
6. **No `print()`.** Use `LoggerPort`.
7. **Errors** inherit `app.domain.exceptions.DomainError`. Adapters wrap
   external errors before crossing the port boundary and keep `__cause__`.
8. **No singletons** except through `lru_cache` in `api/deps.py`.
9. **No new abstraction without a second concrete implementation in sight.**
10. **Audio bytes are opaque** below the API layer: relayed, never interpreted.
11. **Resilient to every unavailable integration (only a bad `BYTE_API_TOKEN` stops the boot; everything else degrades and shows in `/diagnostics`).** A device, vendor, database or model
    that is off, unreachable or slow (owner away, lamp unplugged, Postgres down, API out)
    must never stop the app from booting, block a request, or break another feature. Every
    vendor call has a short bounded timeout (no long retry loops); the failure stays inside
    its own device or section (the panel shows the device greyed as unavailable, a tool
    reports it to the model, the background loop logs and retries later); sections and
    devices are read concurrently so one timeout is not added to the others.

## Testing

- **TDD required for:** `Registry`, `ToolRunner` (full confirmation matrix),
  `is_affirmative`, `PendingActionStore`, the chat loop, `RunLiveSession`, use
  cases, domain entities with logic, router and auth behavior, settings
  validation.
- **Port contract suites**: one per port, run against every adapter, including
  negative cases (unknown device → `DomainError`). In-memory passes now; real
  adapters must pass the same suite (integration marker).
- **Test doubles**: `ScriptedChatModel`, `ScriptedLiveSession` under
  `tests/fakes/`. Time-dependent tests use the injected clock and never sleep.
- **Coverage ≥ 80%**, enforced in `pyproject.toml`. Only `adapters/openai/**`
  (and pure-ABC `ports/`) are omitted.
- **Integration tests** against a real vendor are marked `integration` + `slow`
  and are **excluded from the default `pytest`** run.
- **Layout mirrors source:** `tests/unit/<layer>/test_<module>.py`.
- Never mock the system under test. Never mock Postgres. Never let a unit test
  reach OpenAI, Tuya or Google.

## Tooling

Python tools run from `backend/` or `voice/` (each holds its own `pyproject.toml`; `voice/` needs
`pip install -e ../backend` for `app.*`); the panel's tests run with
`node --test frontend/tests/*.test.mjs` from the root.

| Tool | Role | Command |
|---|---|---|
| `ruff` | lint + format | `ruff check . && ruff format .` |
| `pyright` | type check (strict) | `pyright` |
| `pytest` | tests + coverage | `pytest` |
| `pre-commit` | gate before commit | `pre-commit run --all-files` |

Python 3.12+. Pyright config lives in `pyproject.toml` — do not add a
`pyrightconfig.json`, it silently overrides that file and drops strict mode.

## Conventions

- **Naming:** modules `snake_case`, classes `PascalCase`, functions
  `snake_case`, constants `UPPER_SNAKE`.
- **Imports:** absolute from `app.*`. No relative imports across layers.
- **Line length:** 100.
- **Docstrings:** public ports and use cases only. One-line summary; args and
  returns only when non-obvious.
- **No comments explaining *what*** — names do that. Comments only for
  non-obvious *why*, and for `ponytail:` markers on deliberate simplifications.
- **Suffixes:** Pydantic models end in `Schema`, ports end in `Port`, domain
  entities have no suffix. Use cases are verb phrases (`ProcessChatMessage`).
- Code, comments, docs and commits in English. The assistant's speech and agent
  prompts are in Brazilian Portuguese — a content decision, not a code one.

## Commits

Conventional Commits, enforced by pre-commit: `feat`, `fix`, `refactor`,
`test`, `chore`, `docs`, `perf`, `style`, `ci`, `build`, `revert`. Scope
optional — `feat(live): add realtime session adapter`.

## Current state

Spec 1 is done: chat and live voice run end to end on in-memory home, calendar and
expense adapters. What is left is replacing those adapters with real ones.

| Piece | Status |
|---|---|
| Hexagonal skeleton, structlog, in-memory store | done |
| Domain types, ports, `Tool`, `ToolRunner`, confirmation | done |
| OpenAI `ChatModelPort` + chat loop, `POST /messages` | done |
| Auth (bearer), input limits, boot validation, JSON logs | done |
| In-memory Home / Calendar / Expenses adapters | done |
| `WS /live` + OpenAI Realtime adapter | done |
| TLS, LAN exposure, locked dependencies, non-root image | done |
| Speech service (`voice/`, own `pyproject.toml`): wake word "Ei Byte" (trained on the PC in `voice/training/`, model in `voice/models/`), `/live` over the server's mic and speaker | in progress (Spec 2: code done, hardware checks pending) |
| Tuya, ThinQ, Spotify adapters | done |
| Google Calendar adapter, reminders/alarms, Piper TTS, `/ws/notifications` (Spec 3) | done (real Google and Docker image not yet checked by hand) |
| Gemini Live adapter, A/B against OpenAI | not started (later spec) |
| Project knowledge (pgvector + local embeddings) and panel project terminal (Spec 4) | done (opening by voice in the panel not checked by hand) |
| Weather: tools, panel section, `/ws/panel` push (Spec 6) | done |
| `frontend/` + `backend/` split, Caddy in front, LAN self-hosting (Spec 7) | done (on the server laptop not yet checked by hand) |
| Postgres for conversations, OAuth tokens, reminders | not started (later spec) |
| Lynus driving Claude Code on its own (Spec 5) | done (hooks spiked on `claude` 2.1.310) |
| Device sessions: sign in once per device, refresh tokens (Spec 8) | done |
| Scenes + `home_status`, owner memory, daily briefing, scheduled/recurring actions, Google Tasks lists, FinFlow money, persistent chat, ntfy phone push, local fast path (`docs/jarvis/`) | done (real Google/ntfy not yet checked by hand) |
| Round 2 (`docs/jarvis/plans/11`–`17`): Notion check-in/edits + evening nudge, Go/running day cards + block alerts, weekly report, panel "Hoje" timeline, Saúde exams, wake/sleep routines + `say`, server status + phone alerts (host timer, no Docker socket) | done (real Notion writes, Saúde in Docker, host timer not yet checked by hand) |
| Round 3 (plans 18–20): diagnostics (`GET /diagnostics`, tool, fast path, phone alert), only a bad `BYTE_API_TOKEN` stops the boot, panel money/health/today visuals, Android today/money/health/system screens | done (Android UI not yet checked on a phone) |
| ESP32-S3 body (`firmware/`, ESP-IDF 5.4): tap-to-talk `/live`, reminders/alarms, pixel face with mood, focus minutes and attention, 6 s answer window after a question | code builds, pure logic host-tested; hardware not yet checked by hand; wake word needs a microWakeWord model |
| Android app + widget over Tailscale (`app/android/`) | done (emulator smoke only; real phone, widget and voice not yet checked by hand) |
| Documents by Claude Code (Spec 9) | done (worker install and real `claude` run not yet checked by hand) |
| Camera snapshot (Spec 10, segment `cameras`, ONVIF) | backend done; panel/app view pending (PC) |
| Camera live view + PTZ (Spec 11, go2rtc + WebRTC) | backend + go2rtc deployed, both cameras streaming (H.265 re-encoded to H.264 by go2rtc's ffmpeg); panel/app viewer pending (PC) |
| Muse bridge: Byte delegates tasks to Meta's Muse (Spec 12, `docs/superpowers/specs/2026-12-08-muse-bridge-design.md`) | done (bridge live via Funnel and checked with Muse; Byte side not yet checked by hand) |
| Voice fixes (Spec 13): local speech VAD, wake peak 0.87, recordings + labelling page + training pack, optional owner filter, firmware clock | server side done, API deployed 2026-12-23; real Gemini conversation and board not checked by hand, owner filter not trained on the service; new wake model (`novo2`) trained, needs `BYTE_VOICE_PATIENCE=2`, not yet in `voice/models/` (PC); panel/app share pending (PC, `docs/handoff-notebook.md`) |
| Byte speaks first (Spec 14): notice gate (quiet hours, held, missed, muted), presence, questions with an answer window, holidays, study/weather/bill/holiday triggers, habit offers, `anything_to_know`, `shift_today` | server side done, API deployed 2026-12-23; no real Notion, FinFlow, ThinQ, phone or microphone tried; the app's geofence and the panel's `holiday` item pending (PC, `docs/handoff-notebook.md`) |
| Personality (Spec 15): persona file, varied phrases, status (mood, focus, attention), focus mode, diary, optional Gemini voice for reminders, voice message, `find_phone` | server side done, API deployed 2026-12-23; no real Gemini TTS, Google Tasks, phone or board tried; panel and app screens pending (PC, `docs/handoff-notebook.md`) |
| Parcels (Spec 16): one list, notices, PacoteVício, public links, store e-mails, phone notices | server side done, API deployed 2026-12-23; no real API, page, mailbox or phone tried; store patterns unproven until the owner sends samples; panel and app screens pending (PC, `docs/handoff-notebook.md`) |

## Before you finish

Run `ruff check`, `pyright`, `pytest`. Three green = ship.

**Owner's rule (2026-12-08):** every new feature or fix that a client can notice (route, tool,
segment, auth, push, behaviour, error) updates `docs/byte-api.md` — the integration guide for
other agents and projects — and adds a line to its Changelog, in the same commit. Route-level
detail still goes in `docs/web-api-contract.md`. Read
`docs/ARCHITECTURE.md` for the *why* (some ADRs are superseded by the spec) and
`docs/CONVENTIONS.md` for the *how*.

## Anti-patterns (reject on sight)

- Anything from **Explicitly out of scope** above.
- Pydantic in `domain/` — boundary leak.
- OpenAI, Tuya or Google SDK types outside their adapter package.
- Agno, a Team, or per-segment sub-agents — superseded by the single agent (Lynus is the
  owner's one sanctioned second agent, for Claude Code only).
- A use case importing an adapter directly — go through the port.
- Intent classification written by hand, or a `match` on segment names.
- A fallback tool set when a named segment is unknown — fail loudly (`404`).
- Audio decoded, transcribed or resampled below the API layer / adapter.
- A tool that accepts an arbitrary device ID or spreadsheet ID from the model.
- Confirmation enforced only in the prompt, or a pending action that survives
  more than the next utterance.
- Treating a cache of Google data as the source of truth.
- Logging tool arguments, transcripts or content; `print()` or naked `logging`.
- Exposing the service on a network without the token and TLS.
- A test that mocks the system under test, or reaches a real vendor by default.
- One unavailable integration stalling or erroring the boot, the panel, chat or another tool.
- Function > 50 lines, or a class with > 5 public methods, without
  justification.
