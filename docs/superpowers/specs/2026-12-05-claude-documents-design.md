# Spec 9 — Documents written by Claude Code

## Intent

The owner asks Byte, by chat or voice, for a document: "monta um relatório dessa semana",
"salva a história do Brasil", "cria um PDF sobre X". Byte does not write it. It hands a short
request to an ephemeral, headless Claude Code (Opus) on the server, which researches and writes
an artifact-style page. When the page is ready Byte tells the owner by voice, on the phone and in
the panel. The document is then readable on the server, in the web panel and in the Android app.

**Why:** the owner pays Gemini per token; Claude Code runs on the owner's Claude subscription.
Moving the long writing (and the research) to Opus cuts API spend and gives better documents.
Gemini only spends tokens on a title and a one-paragraph request.

## Goals

- One tool, `create_document`, in chat and live. It returns at once; the work is asynchronous.
- Each document is a self-contained `index.html` (artifact style: inline CSS/JS/SVG, printable
  on A4) plus a `documento.pdf` rendered from it.
- When a job ends, ready or failed, Byte announces it once: Piper voice through
  `/ws/notifications`, ntfy on the phone, and a `{"type":"documents"}` push on `/ws/panel`.
- Panel and Android app: a "Documentos" list (status, open, PDF, delete).
- On the server the documents are plain files the owner can open.

## Non-goals

- "Salva isso" (save the last reply). Tools do not see the conversation; out of scope.
- Editing a document after it is made, or follow-up rounds with Claude. A new request makes a
  new document.
- Creating documents straight from the panel or app without the agent (`POST /documents`).
- Publishing to claude.ai, Google Drive or anywhere outside the server.
- Automatic deletion. The owner deletes from the panel or app.

## Anti-goals (fails even if it works)

- Claude Code able to read Byte's secrets (`~/byte/.env`, the data volume, backups) or the owner's
  home. A web page read during research may try to steer it; it must find nothing to steal.
- The owner's Claude login, or the `claude` binary, inside the Byte container.
- Generated HTML able to reach the panel's or app's tokens.
- Gemini writing the document body (that is the cost this spec removes).
- A stuck or failed job that stays silent, or a job announced twice.
- The worker down, the folder missing or Claude unavailable breaking boot, chat or another tool
  (hard rule 11).

## Approaches

1. **Worker on the host, outside the container — picked.** Byte drops a job file in a shared
   folder; a systemd unit on the host runs `claude -p` in an empty job folder as a dedicated
   user; Byte polls the folder and announces. The Claude login never enters the container; same
   "host writes, container reads" pattern as `host-status`.
2. Claude Code inside the container (node + `claude` in the image, `~/.claude` mounted
   read-write). Simpler flow, but the container holds the owner's Claude login, the image grows
   ~200 MB, and a steered Claude runs next to every Byte key. Rejected.
3. Same worker, but Claude publishes a real claude.ai artifact and Byte keeps only the link. No
   viewers to build, but the document lives on claude.ai, opens only where the owner is logged
   in, and Byte cannot read or render it. Rejected.

The owner picked 1, with voice notification.

## Design

### Shared folder

`/srv/byte-docs/` on the host, group `byte-docs`, mode `2770` (setgid, group read/write).
Members: the worker user `byte-docs`, the owner (`master`, to open files on the server), and the
container user through `group_add` in a new opt-in `docker-compose.docs.yml` (same pattern as
`docker-compose.organizacao.yml`), mounted at `/docs`. `BYTE_DOCS_DIR=/docs`; unset → the
feature is off (tool not registered, routes 503).

Layout (the folder is the only state; no DB, no index file):

```
/srv/byte-docs/
├── inbox/<id>.json          # written by Byte: {"id","title","request","attachment","created"}
└── <id>/
    ├── job.json             # moved here by the worker when it takes the job
    ├── working              # worker started (empty file)
    ├── work/                # Claude's working directory; the only place it can write
    │   └── index.html       # Claude's output
    ├── index.html           # copied up by the worker when Claude exits
    ├── documento.pdf        # rendered by the worker from index.html
    ├── done | failed        # terminal marker; `failed` holds one short reason line
    └── notified             # written by Byte after it announced; never announced twice
```

Markers sit one level above `work/`, so Claude cannot forge `done`, `failed` or `notified`.

`id`: 12 lowercase hex chars, sha256 of the tool call's idempotency key plus the submit time.
The key alone is not unique: the Gemini chat adapter falls back to `call-{i}` ids
(`adapters/gemini/chat_model.py`), so two separate requests could collide and the second be
dropped while Byte says "Pedido enviado". Every path Byte touches is built from a validated id
(`^[0-9a-f]{12}$`), never from client or model text.

Status, read from markers: `inbox/<id>.json` only → `queued`; `working` → `working`; `done` →
`ready`; `failed` → `failed`.

### Worker (host)

Lives in `deploy/docs-worker/`: `docs-worker.sh`, `prompt.md`, `install-docs-worker.sh`.

- **Dedicated user `byte-docs`** (system user with its own home). `/home/master` is `750` and
  `/srv/drive` is `750`/`700`, so this user cannot read the owner's files, Byte's `.env` or the
  backups. It has its own `claude` install and its own `claude` login (the owner logs in once,
  same Claude account). Its config is clean: none of the owner's hooks, plugins, skills or
  global `CLAUDE.md` load into document jobs.
- **Trigger:** system units `byte-docs.path` (`DirectoryNotEmpty=/srv/byte-docs/inbox`) +
  `byte-docs.service` (`Type=oneshot`, `User=byte-docs`, `UMask=0007`). One run drains the inbox
  oldest first, one job at a time, then exits.
- **On start:** any `<id>/` with `working` and no terminal marker (power loss, reboot) gets
  `failed` with "interrompido". `byte-docs-boot.timer` (`OnBootSec=2min`) also starts
  `byte-docs.service` after each boot, so this sweep runs even when the inbox is empty; a timer
  rather than `WantedBy=multi-user.target`, so a long job never holds the boot.
- **Per job:** move `inbox/<id>.json` to `<id>/job.json`, touch `working`, then run, with
  `<id>/work/` as working directory and a 20-minute `timeout`:

  ```
  claude -p --model opus \
    --tools "Write,Edit,WebSearch,WebFetch" \
    --permission-mode dontAsk \
    --allowedTools "Write(./**)" "Edit(./**)" "WebSearch" "WebFetch" \
    --setting-sources user --strict-mcp-config --no-session-persistence \
    --append-system-prompt-file prompt.md
  ```

  with the job's title, request and attachment on stdin. **No `Read`, `Glob`, `Grep` or `Bash`:**
  Claude cannot open any file, so neither its own login (`~byte-docs/.claude/.credentials.json`,
  which the `claude` process itself must read, so the OS cannot hide it) nor other jobs' documents
  can be read and sent out through WebFetch. Everything it needs comes on stdin; `Edit` works on
  the file it wrote itself. Writes outside `work/` are denied by `dontAsk` plus the scoped `Write(./**)`/`Edit(./**)` rules.
  WebFetch stays open to any domain (research needs it); the most a steered page could pull out
  is the job's own request and attachment. Flags were checked against `claude --help` on
  2.1.337; the builder confirms with a spike, the way Spec 5 spiked hooks: no file read outside
  `work/`, no write outside `work/`, WebSearch and WebFetch work, `Edit` after `Write` works.
  The unit sets `DISABLE_AUTOUPDATER=1`: update the worker's `claude` by hand and re-run the
  spike after each update, since a new version may change these flags.
  Spiked on claude 2.1.337 on 2026-12-05: `acceptEdits` + bare `Write` allowed writes outside the cwd; `--permission-mode dontAsk` with `Write(./**)`/`Edit(./**)` confined them, reads stayed impossible, WebSearch and Edit-after-Write worked. Spiked again on 2026-12-05: `@path` mentions in piped stdin are expanded without Read, so the worker replaces `@` with `＠` in all job text.
- **After Claude:** no `work/index.html` → `failed` ("o Claude não gerou o documento").
  Otherwise copy it to `<id>/index.html`, render `documento.pdf` with headless Chromium (A4,
  print backgrounds, network blocked), then touch `done`. PDF failure still gives `done`: the HTML is the document, the PDF is a copy;
  routes answer 404 for a missing PDF.
- **`prompt.md`** (pt-BR): you write documents for the owner; output exactly one self-contained
  `index.html` in this folder; inline CSS/JS/SVG and data-URI images only, no external requests
  (the viewers block them); artifact-quality layout with a `@media print` A4 style; research the
  web when the request needs facts and cite sources at the end; do not read or write outside this
  folder; if an attachment is present, it is the owner's real data, use it as the source.
- Never logs or echoes request text. The journal gets the id, duration and exit status.

### Byte (container)

Hexagonal, following the codebase:

- `domain/documents.py`: `DocumentStatus` (queued/working/ready/failed), `Document` (id, title,
  status, created, reason). Pure.
- `ports/document_store.py` (`ports/documents.py` is Spec 4's `DocumentSourcePort`):
  `DocumentStorePort` — `submit(job)`, `list()`, `html(id)`, `pdf(id)`,
  `delete(id)`, `unannounced()`, `mark_announced(id)`.
- `adapters/files/documents.py`: `FileDocuments` over `/docs`; in-memory twin for tests; one
  contract suite for both. Group-readable files on submit. Errors wrapped in a `DocumentError`.
- `application/tools/documents.py`: `CreateDocument`, segment `projects`. Args: `title` (≤ 80),
  `request` (≤ 4000), optional `attach` with the single value `"semana"`, which puts the week's
  real data in the job as the attachment, assembled by code (no model tokens for the data).
- `application/week_data.py`: `WeekData.compose()` → plain-text attachment (≤ 20 000 chars)
  for this week (Monday to today): every Notion task with type and status
  (`RoutineSourcePort`), expenses of the last 7 days listed and totalled by category plus the
  month balance (`ExpensesPort`), calendar events of the week (`CalendarPort`), runs from the
  routine (whatever `WeeklyReport` already counts), and next week's first tasks. Same pattern
  as `WeeklyReport`: each section read concurrently with `SECTION_TIMEOUT`; an unavailable
  source becomes one line "indisponível" in its section, never a failed job. The owner chose
  full data over the 600-char spoken summary, accepting that it reaches Claude (Anthropic) with
  each weekly report.
  Refuses when 5 jobs are already queued or working. Returns a short line: "Pedido enviado; aviso
  quando ficar pronto." Not `requires_confirmation`: nothing destructive or physical.
- `application/document_hub.py`: lifespan loop every 10 s. For each finished, unannounced
  document: a `Reminder` ("O documento <title> está pronto." / "Não consegui criar o documento
  <title>.") in `ReminderStorePort`, so it is spoken on the device now or on reconnect, valid for
  2 h like `say`, with `phone_fallback=False` (the push below is the only phone notice); `PushPort.send` (default priority); panel listeners get `{"type":"documents"}`;
  then `mark_announced`. Loop errors are logged and retried next tick. The loop also reports to
  diagnostics: a job queued for more than 5 minutes while no job is `working` means the worker
  is not picking jobs (a job waiting behind a long one is not a stall).
- `/diagnostics`: a "Documentos" section — folder mounted and writable, worker stalled or not.

### API (`/api/v1`, bearer as every other route)

| Route | Answer |
|---|---|
| `GET /documents` | `[{id, title, status, created, reason?}]`, newest first |
| `GET /documents/{id}/html` | `text/html`; 404 until ready |
| `GET /documents/{id}/pdf` | `application/pdf`; 404 if not rendered |
| `DELETE /documents/{id}` | 204; removes the folder (or the inbox file if still queued); 409 while `working` |

`{id}` validated by pattern. Responses carry `Content-Security-Policy: sandbox` and
`X-Content-Type-Options: nosniff`, so opening a URL directly cannot run script on the API origin.
Documented in `docs/web-api-contract.md`.

### Panel (`frontend/`)

A "Documentos" section (`data-in="apps"`): list with status words (na fila, escrevendo, pronto,
falhou + reason), Abrir, PDF, Apagar (asks in the page before `DELETE`). Refreshes on
`{"type":"documents"}`.

**Abrir** fetches the HTML with the bearer token and shows it in an overlay
`<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" srcdoc=…>` with
a CSP `<meta>` and `<base target="_blank">` prepended (`default-src 'none'; style-src
'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:`). No
`allow-same-origin`: the page's script runs in an opaque origin and cannot read `localStorage`
(the refresh token) or call the API. Source links open in a new tab (call made in this spec). **PDF** fetches the blob and downloads
it. Tests under `frontend/tests/` for the status words and the CSP wrapper.

### Android (`android/`)

A "Documentos" screen reached from a Home tab card (same way as the System screen). List as in
the panel, refreshed on screen open and pull-to-refresh. Open → a WebView with JavaScript on,
`blockNetworkLoads = true`, file and content access off, HTML loaded with
`loadDataWithBaseURL(null, …)`; a tapped `http(s)` link is intercepted and opened in the
external browser. PDF → downloaded to the app cache, opened through a
`FileProvider` `ACTION_VIEW` intent. Delete with a dialog. `android/` is untracked: snapshot it
before editing.

### Server

The owner opens `/srv/byte-docs/<id>/index.html` or `documento.pdf` directly; their user is in
the group.

## Constraints

- Hexagonal and hard rules of `CLAUDE.md`; pyright strict, ruff, pytest ≥ 80 %.
- Byte must boot and work with no `BYTE_DOCS_DIR`, no worker, an empty or unwritable folder.
- No new Python dependency in the backend.
- The owner's one-time setup (`sudo` installer, `claude` login as `byte-docs`, `COMPOSE_FILE`
  override with the group id) is documented in `docs/jarvis/FEATURES.md`.
- Opus usage comes out of the owner's subscription limits; the 5-job cap and the 20-minute
  timeout bound it.

## Left to the builder

- How Chromium gets on the host. The snap `chromium` cannot read `/srv`; use Playwright's
  Chromium in a venv owned by `byte-docs`, or Google's `.deb`.
- Network blocking while rendering (e.g. an unreachable proxy flag).
- Exact `docs-worker.sh` structure, the installer's idempotency, and the `group_add` GID
  variable name.
- Panel layout inside the existing section styles; Android composables inside the existing theme.
- Test split: domain, store contract suite, tool, hub (injected clock, fakes for push and
  reminders), routes; a shell-level smoke for the worker with a stub `claude`.
