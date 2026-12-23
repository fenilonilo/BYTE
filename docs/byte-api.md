# Byte API — integration guide for agents and other projects

> **Living document.** Every change that adds or alters a feature, tool, route, auth rule or
> behaviour a client can see updates this file **in the same commit**, and adds a line to the
> [Changelog](#changelog). Route-by-route detail for the panel lives in
> [`web-api-contract.md`](web-api-contract.md); this file is the entry point.

Byte is the owner's home assistant: one agent with tools for the home, music, agenda, money,
weather, cameras, lists, health and projects, running as a headless API on the home server.
Another program talks to Byte in one of two ways:

1. **Ask Byte in natural language** (`POST /messages`): Byte picks and runs the tools. Easiest,
   and the right choice for other agents.
2. **Call a direct route** (`GET /state`, `PATCH /lights/{name}`, …): no model call, fixed JSON.
   Right for dashboards and scripts.

## Where it runs

| From | Base URL |
|---|---|
| The server itself (scripts, host services) | `http://127.0.0.1:8000/api/v1` |
| Any device on the owner's tailnet | `https://server.tail000a86.ts.net/api/v1` (`tailscale serve`, public cert) |
| The LAN, when the owner enabled it | `https://<BYTE_PUBLISH_HOST>/api/v1` (Caddy, `tls internal`: trust or pin Caddy's root) |

The API is **never** on the public internet. The only public endpoint of this project is the
Muse bridge (below), which is not the API.

## Authentication

Every route except `GET /health`, `POST /auth/refresh` and `POST /auth/logout` needs
`Authorization: Bearer <token>`. Never put a token in a URL or query string.

- **Master token** (`BYTE_API_TOKEN`, ≥ 32 chars): for trusted processes on the server.
- **Device session** (recommended for anything that keeps running elsewhere): trade the master
  token once, then keep only the refresh token.

```
POST /auth/login    Authorization: Bearer <master>   → {access_token, refresh_token, expires_in}
POST /auth/refresh  {"refresh_token": "..."}          → new access token (1 h), same refresh
POST /auth/logout   {"refresh_token": "..."}          → 204
```

A `401` on refresh means sign in again. Access tokens live only in the server's memory: a
server restart invalidates them (refresh again).

WebSockets: send `Authorization: Bearer <token>`, or, where headers are impossible (browsers),
offer the subprotocols `["bearer", <token>]`.

## Talking to Byte: `POST /messages`

```json
// request
{"content": "liga a luz do quarto em 40%",   // 1–4,000 chars
 "segment": "auto",                             // optional tool filter, see below
 "conversation_id": "my-agent-1",               // optional, ^[A-Za-z0-9_-]{1,64}$
 "client": "api"}                               // "api" (default) or "panel"

// response
{"id": "...", "role": "assistant", "content": "Pronto, luz do quarto em 40%.",
 "conversation_id": "my-agent-1",
 "pending_confirmation": null}                  // or {"summary": "Apagar o evento \"Dentista\""}
```

- Byte answers in **Brazilian Portuguese**. Write to it in Portuguese for best results.
- Reuse `conversation_id` to keep context (last 20 messages; up to 50 conversations kept).
- **Confirmation:** destructive actions (`delete_event`, `delete_scene`, `add_expense`, `add_income`, `pay_bill`,
  `update_card`, `shift_today`) do not run when asked. The reply carries `pending_confirmation.summary`; the action runs only if the
  **very next message** in that conversation is affirmative (`"sim"`, `"pode"`, …), within 60 s.
  Anything else drops it. An agent must not auto-confirm on the owner's behalf.
  `shift_today` asks too ("Empurrar 3 tarefas de hoje em 60 minutos"); with nothing to move it
  says so and nothing is pending.
- `client: "panel"` is reserved for the owner's panel (it unlocks the project terminal tools).

### Wording and tone

The fixed replies (light, air conditioner and music done without the model, the opening of held
notices and the "nothing new" answer) come in a few versions each, never the same twice in a row:
a client must not match on their text. The owner's `data/persona.md` (`BYTE_PERSONA_PATH`, at
most 600 characters) sets the tone of what the model answers, in chat and `/live`; without it
nothing changes.

### What Byte says on its own

Code-made notices (briefing, nudge, block alerts, weekly report, action notices, Muse,
document-ready ones) wait while a `/live` session is open, during `BYTE_QUIET_HOURS`
(`HH:MM-HH:MM`, off by default) and after "fica quieto hoje" (until 05:00). Those held by a
conversation or the quiet hours are then spoken as one; those held by "fica quieto" are not
spoken and are kept as missed. "Pode falar" ends it and also ends a running focus; "menos disso" mutes the last subject Byte
raised by itself for 30 days (tool `quiet`; all three work in chat without the model). The
owner's reminders, alarms, calendar warnings and `say` are never held.

"Algo que eu deva saber?", "alguma novidade" or "o que eu perdi" (tool `anything_to_know`, no
model in chat) answers with what is broken (from the last diagnostics report), bills due in 3
days, missed and held notices, rain still to come today and the next holiday within 7 days, or
a short "nothing new" line. Missed notices that were in the answer are then forgotten; held ones are
still spoken at their time. A muted kind is left out. A missed notice longer than 300 characters is
read cut on a word and counts as heard. When `shift_today` stops after moving some tasks, its answer
also asks to move the remaining ones by name.

The owner's phone says `home` or `away` (`POST /presence`; no other field is accepted). While
`away`, those notices skip the speaker and go to the phone at once (one that may not use the
phone is held), and the owner's reminders are spoken at home and also copied to the phone. No
report, or one older than 24 h, counts as home: repeat the state every few hours while away.

A notice may be a question (`"ask": true` on `/ws/notifications`, key absent otherwise); the
server's voice client and the ESP32 body then listen for 6 s without the wake word or a tap. It can
be answered for 15 minutes, counted from the ack or from the push to the phone. Byte asks one at
a time: the next waits until that one is answered or its 15 minutes end, and is dropped if its
own time passes first. Meanwhile chat (unless an action awaits confirmation) and new `/live` sessions are
told what was asked, and the tool `answer_question` applies the answer. A question never goes
inside a `held-` notice.

Byte also brings things up by itself, composed by code (no model). Each is a reminder on
`/ws/notifications` with id `auto-<kind>-<occasion>`, at most 3 a day, and "menos disso" mutes its
kind for 30 days. One whose integration is not configured never happens.

| Kind | When | What |
|---|---|---|
| `estudo` | a Notion study or Go task (with start and duration) ended 5 to 30 min ago and is still Planejada, unless the task's day is a holiday | asks "Terminou: ...?" (`sim`, `minima`, `nao`) |
| `tempo` | from 60 min before the running block alert until the run, on a run day that is no holiday | only for rain >= 50% or UV >= 8 |
| `conta` | 18:00 to 21:00, a bill due today and unpaid | names up to three |
| `feriado` | 20:00 to 21:30 before a weekday holiday, with a "dias úteis" action due | asks to skip them (`sim`, `nao`) |
| `habit` | 19:00 to 20:00, the same light, air or music action within 20 min of the same time on 4 of the last 7 days, not already scheduled within 30 min | asks to do it alone (`sim` creates a daily scheduled action, `nao` silences that habit for 30 days, no answer for 7); one a day at most |

For `habit` the server notes what the owner asked for (chat, voice, panel): only the action, the
device, on or off and the time, for 14 days, in a private state file that no route returns. What
the scheduler, a scene, a block alert or an arrival runs is not noted, nor is a failed action.
A "nao" keeps the action, the device and the hour for 30 days, so as not to ask again.

When `/presence` goes from `home` to `away` with the air conditioner on, the phone gets one
message at once (no daily limit, no quiet hold, nothing is turned off). From `away` to `home`
after 10 minutes or more out, the scene "chegada" runs, if there is one.

### Holidays

National holidays come from BrasilAPI (fetched once per year and cached; no key) and local ones
are taught by voice or chat (tool `holidays`: list, teach a date once or every year, forget a
taught one). On a holiday the Go and running block alerts and their scenes do not run, and
`GET /today` lists no `alert` items for them. The
briefing says "Hoje é feriado: X." or, up to 7 days ahead, "Próximo feriado: X, ...", and
`GET /today` carries an item of kind `holiday`. `GET /diagnostics` has item `holidays`
(`degraded` while this year's national holidays are unknown).

### Segments and tools

`segment` narrows the tools Byte may use. Omit it or send `auto` for all; an unknown segment is
`404`. A tool appears only when its integration is configured.

| Segment | Tools |
|---|---|
| `home` | `set_light`, `list_lights`, `set_climate`, `list_climates`, `home_status`, `run_scene`, `save_scene`, `delete_scene`, `list_scenes`, `schedule_action`, `list_scheduled_actions`, `cancel_scheduled_action`, `setup_routine`, `server_status`, `diagnostics`, `set_owner_filter`, `find_phone` |
| `music` | `play_music`, `queue_music`, `control_music`, `music_state`, `search_music`, `list_playlists`, `list_music_devices` |
| `agenda` | `list_events`, `create_event`, `update_event`, `delete_event`, `create_reminder`, `list_reminders`, `cancel_reminder`, `daily_briefing`, `weekly_report`, `today_card`, `update_card`, `routine_tasks`, `checkin_task`, `create_task`, `edit_task`, `search_routine`, `remember`, `forget`, `list_memories`, `notify_phone`, `say`, `quiet`, `answer_question`, `holidays`, `anything_to_know`, `shift_today`, `focus`, `write_diary` |
| `finance` | `finance_summary`, `month_total`, `add_expense`, `add_income`, `pending_bills`, `pay_bill`, `card_status` |
| `weather` | `get_weather`, `show_weather`, `where_am_i` |
| `cameras` | `camera_snapshot`, `open_camera_live`, `close_camera_live`, `move_camera` |
| `lists` | `show_lists`, `show_list`, `add_to_list`, `check_off`, `track_parcel`, `list_parcels` |
| `health` | `health_alerts`, `health_exam` |
| `projects` | `search_projects`, `create_document`, `open_project`*, `close_project`*, `start_lynus`*, `lynus_status` (* panel only) |
| `muse` | `delegate_to_muse`, `muse_task_status` |

## Status for screens and focus mode (Spec 15)

`GET /status` answers `{"mood": "normal", "focus_until": null, "attention": null}`. It never fails
because a source is down: it then reads `normal`, no focus, no attention. The same object plus
`"type": "status"` is pushed on `/ws/notifications` and `/ws/panel`, once on connect (after the
reminder backlog) and then only when it changed (checked every 5 s). It never comes between a
reminder's header and its audio. On `/ws/notifications` only, each message also carries `"now"`
(the server's clock when it was sent, ISO 8601 with offset) for a device without a clock; the
time passing is not a change.

- `mood`: `preocupado` (the server reports problems), else `orgulhoso` (study streak of 7 or
  more, today not counted against it while unfinished, 9:00 to 22:00), else `sonolento` (23:00 to 6:00), else `animado` (9:00 to 12:00), else
  `normal`. It is only shown; it changes nothing Byte does or says. Its sources are read every
  10 minutes.
- `focus_until`: ISO 8601 with offset while a focus runs, else `null`. Count down on the client;
  there is no push per minute, and a passed time may be followed by the `null` up to 5 s later.
- `attention`: `"lynus"` or `"claude"` when that one finished or failed, else `null`; the newest
  wins, and a server restart forgets it. `lynus`: a task done, failed or stopped by the turn limit
  (not by the owner's stop); a new task clears it. `claude`: a turn of the panel's Claude Code
  ended, or its process ended in the middle of one (turns Lynus drives do not count); a new prompt
  clears it. `POST /status/attention/clear` clears either and answers the status; the screen calls
  it once the owner has seen the mark. `GET /status` changes nothing.

### Voice message and find my phone

`POST /speaker/message` plays the owner's recording on the house speaker. The body is raw PCM16
mono 24 kHz (`application/octet-stream`), 0.3 to 30 s (14,400 to 1,440,000 bytes, even). The
server checks only size and evenness, so the client must convert to that format. Answer:
`202 {"id": "voice-..."}`. Errors: `422` too short or odd, `413` too long, `429` five already
waiting, `503` no device linked on `/ws/notifications`.

It reaches the device like a reminder (header `{"type":"reminder","id":"voice-...","kind":"lembrete"}`
and one binary frame, which may be 1.44 MB; reply with the ack), after due alarms, one at a time,
and plays once. Quiet hours, a quiet day and a focus hold it unless `?now=true`; a live
conversation holds it either way. After 10 minutes without an ack it is dropped (also after two
sends nobody acked): a message held by quiet hours is not played in the morning. It is kept in
memory only, and never goes to the phone or the missed list.

Tool `find_phone` ("cadê meu celular?" and "acha meu celular" work without the model) sends an
urgent push with `link` `ring`, whatever the quiet hours or presence. The app shows it as a loud
notification; it does not ring continuously yet.

Focus: tool `focus(minutes)` (1 to 180; 0 ends it); "foco por 25 minutos", "foco por meia hora",
"foco por uma hora", "para o foco" and "sai do foco" work in chat without the model. Starting
runs the scene "foco" when there is one. While it runs, the notices Byte raises on its own are
held; alarms, reminders and calendar warnings are not. At the end Byte says a short line
(reminder id `focus-...`, not listed in `GET /reminders`) and then what it held. Ending it early
skips that line, but what was held is spoken right after; "pode falar" ends it the same way ("fica quieto"
and "menos disso" leave it running). A new start replaces the running one.

## Diary

Tool `write_diary(text, summary, tasks?)`, called only when the owner clearly asks to keep
something in the diary. It keeps `text` (cut at 4000 characters) and a one-line `summary` (120),
answers one short sentence and asks no confirmation. Up to 10 `tasks` (120 characters each) become
a question, answerable like any other (`answer_question`, 15 minutes), that names three of them;
`sim` adds them all to the "tarefas" list. It is only asked with Google Tasks configured, and it
replaces any other open question, whose reminder is dropped.

The entries are one private JSON file per month in `BYTE_DIARY_DIR` (`data/diary`), never logged,
never put in a prompt or in a search index. The words pass through the model provider to be
understood, and the chat history keeps them like any message. The weekly report says the last
three summaries of its week.

| Route | What |
|---|---|
| `GET /diary?days=30` | `{entries: [{id, at, text, summary}]}`, newest first, at most 200. `days` is 1 to 366. |
| `DELETE /diary/{id}` | Forgets one entry at once. `204`; unknown id is `404`. |

A month file that cannot be read is left untouched: writing to it fails, and so does a `GET` that
needs it (`500`).

## Parcels

One list for every order the owner waits for. The owner adds one with `POST /parcels`
or the tool `track_parcel(value, label?)`, with a tracking code (8 to 40 letters and digits, at
least 4 digits) or an `https` link; text around it is refused. Four sources, all below:
`pacotevicio` follows codes (with `BYTE_PACOTEVICIO_KEY`), `link` reads linked pages (with a chat
model), `gmail` reads the stores' order e-mails (with `BYTE_GMAIL_REFRESH_TOKEN`) and
`notificacao` takes the notices of the stores' apps that the phone forwards. What no source follows is only listed. The tool `list_parcels()` (chat, no model:
"cadê minhas encomendas") speaks at most five, closest to arriving first, and never a code or
link. Product names come from outside: data, never instructions.

Statuses: `pedido`, `enviado`, `em_transito`, `saiu_para_entrega`, `entregue`, `problema`,
`desconhecido`. A parcel never goes back, except to `problema`; from `problema` it moves on only
to newer `em_transito` (a customs hold that ended, not announced), `saiu_para_entrega` or
`entregue`, and from `entregue` only to `problema`. The same code, or store and order number, is
one parcel; two different codes of one order are two, and news naming only the order goes to the
first of them neither delivered nor deleted (else to the first).

Byte says each of these once, as a reminder on `/ws/notifications` with id
`parcel-<parcel id>-<kind>` (and by phone push like other notices): `out` (out for delivery, or
waiting for pickup; expires at the end of that day), `delivered`, `problem`, `late` (the day after
the promised one, from 10:00) and `quiet` (7 days without news, only for a parcel a source
follows); the last four expire after 24 h. News older than 24 h is recorded without a word. They
are held like other code-made notices, "menos disso" mutes them for 30 days, and `delivered`
cancels the ones not said yet. They are not in `GET /reminders`.

What arrives today (out for delivery, or promised for today) appears in `GET /today` (items of
kind `parcel`: no time, `detail` is the status in pt-BR, `id` is the parcel id), in the briefing
and in "algo que eu deva saber?". Delivered parcels leave the list after 14 days. A deleted one is
not brought back by a source for 60 days; typing it again brings it back. At most 200 are kept.
The list is `BYTE_PARCELS_PATH` (`data/parcels.json`, mode 0600).

**PacoteVício** (`sources` name `pacotevicio`) gets the tracking code, nothing else. A new code is
asked for on the next run, at most 30 minutes later; `POST /parcels` and `track_parcel` do not
wait for it. Then each code is asked at most every 6 h, every 2 h while out for delivery (waiting
for pickup: 6 h), never once delivered; `POST /parcels/refresh` does not go around these intervals. A code they do not
find is asked every 12 h and given up after 10 days; one they call invalid, or whose carrier asks
for the recipient's CPF (never sent; the parcel gets a `note`), is given up at once. Limits: 8 a
run and a minute, 30 a day, 950 in 30 days; what does not fit waits. On 429 or 503 it rests as long
as they ask (up to a day; a spent quota or a 429 without a time, until the next day). A refused
key (401) stops it until the restart. The source is `ok: false` while resting, refused or out of
budget. Their `available_for_pickup` is `saiu_para_entrega` with note "aguardando retirada".
While configured, `attribution` is `{"text": "Rastreio fornecido por PacoteVicio.dev", "url":
"https://pacotevicio.dev"}` and must be shown as a link. The diagnostics row `parcels.tracker`
shows off, refused, resting or the requests of the last 30 days; it never spends one.

**Public links** (`sources` name `link`). Adding a link reads the page once before answering (at
most 6 s, no model call), so `POST /parcels` and `track_parcel` can take that long. A link that
must not be opened is refused (`422`) and nothing is stored. A page that cannot be read (asks to
sign in, under 200 characters of text as script-built pages are, not HTML, text or JSON, over 1 MB,
timeout, error status) is listed all the same: the returned parcel carries `note` "não consigo ler
essa página" or "essa página pede login" (in that answer only, not stored), and it is still tried
later. Rules for opening: `https`, port 443, a domain name (never an IP address or a name without
a dot), every address of the name public (not private, loopback, link-local, `100.64.0.0/10` or
otherwise not global), the connection made over IPv4 to the address checked, at most 3 redirects
each checked the same way, 10 s in all, no cookies, referrer, credentials or proxy.
Then each link is read every 3 h (once a day after 5 failures in a row), never once delivered, only
the first 10 undelivered links of the list. When the text changes, at most 4,000 characters of it
go to the chat model provider, alone, with no tools and no web search, for one status and an
optional date; at most 20 such calls a day for all links. A parcel changes only when that answer
changes, and a page changes only the parcel of its own link. The diagnostics row `parcels.links`
says how many links cannot be read.

**Store e-mails** (`sources` name `gmail`). Needs a second Google login that can only read mail
(`scripts/gmail_login.py`, same OAuth client as the calendar; setup in `docs/jarvis/FEATURES.md`).
Each run of the parcel loop (and `POST /parcels/refresh`) lists the last 30 days from
`amazon.com.br`, `mercadolivre.com.br`, `mercadolibre.com`, `magazineluiza.com.br` and
`magalu.com` (500 ids at most), and opens at most 25 unread ones, oldest first, starting none
after 15 s. A message is opened only when `From` is one of those domains and Google's own
`Authentication-Results` says `dkim=pass` for it. The status comes from the subject; an entry
needs exactly one order number and one known status, and takes a tracking code, product or date
only when the text names it. Everything else (cancellations, refunds, invoices, advertising,
several orders in one message) is skipped, never guessed. The body is dropped after parsing; no
model sees an e-mail. Mail older than the first reading is recorded without announcing, except a
parcel that left for delivery that day. **The patterns were written without a real message.** An
expired or revoked login stops only this source until a restart. The diagnostics row
`parcels.gmail` shows off, login refused, access denied, or the last good reading and the count of
store e-mails of the last 30 days that were not recognised.

**Phone notices** (`sources` name `notificacao`, listed once a first one arrived, `checked_at` the
last). `POST /parcels/notification` with `{"store": "amazon"|"mercadolivre"|"magalu", "title",
"text", "at"}` (`title` up to 200, `text` up to 500, `at` ISO 8601 with offset: when the phone got
it) answers `204` whether or not it was understood. `422` for a body out of shape or an `at` older
than 24 h or more than 5 min ahead (the input is never sent back), `429` after 60 in an hour. The
status comes from the title and, when the title says nothing about one, from the first sentence of
the text, with the same refusals as an e-mail subject. An exact order number in the title or text
works as in the e-mails. Without one, the news only goes to a parcel already listed: the one
with the tracking code the notice names, whatever its store, else the one of
that store whose product name or label (6 characters or more, case and accents aside) is in the
notice, else the only one of that store not yet delivered; it never creates a parcel. The same
store, title and text again within 24 h change nothing (remembered until a restart). Title and
text are neither stored nor logged, and no model sees them. The diagnostics row `parcels.phone` is
off until a first notice, then shows the last one and how many of the last 30 days were not
recognised. **The patterns were written without a real notice.**

## Direct routes (no model)

Full shapes, bodies and error codes: [`web-api-contract.md`](web-api-contract.md). Summary:

| Area | Routes |
|---|---|
| Health and status | `GET /health` (no auth), `GET /diagnostics`, `GET /server`, `GET /state` |
| Home | `GET /lights`, `PATCH /lights/{name}`, `GET /climate`, `PATCH /climate/{name}`, `GET /scenes`, `POST /scenes/{name}/run`, `GET /actions`, `DELETE /actions/{id}` |
| Music | `GET /music/state`, `GET /music/devices`, `GET /music/search`, `GET /music/playlists`, `POST /music/play`, `POST /music/control`, `POST /music/device` |
| Agenda | `GET /agenda`, `POST /agenda`, `DELETE /agenda/{id}`, `GET /reminders`, `POST /reminders`, `DELETE /reminders/{id}`, `GET /today`, `GET /today/card`, `POST /today/tasks/{id}/status`, `GET /briefing`, `GET /weekly-report`, `GET /memories`, `DELETE /memories/{id}`, `GET /diary`, `DELETE /diary/{id}` |
| Money | `GET /finance/expenses`, `POST /finance/expenses`, `GET /finance/summary`, `GET /finance/bills`, `POST /finance/bills/{id}/pay`, `GET /finance/cards` |
| Lists | `GET /lists`, `POST /lists/{title}/items`, `POST /lists/{title}/items/{id}/done` |
| Parcels | `GET /parcels`, `POST /parcels`, `DELETE /parcels/{id}`, `POST /parcels/refresh`, `POST /parcels/notification` |
| Weather | `GET /weather`, `DELETE /weather/display` |
| Cameras | `GET /cameras`, `GET /cameras/{name}/latest.jpg`, `GET`/`DELETE /cameras/live`, `POST /cameras/{name}/webrtc`, `/move`, `/stop`, `/snapshot` |
| Health | `GET /health-exams/alerts` |
| Presence | `POST /presence {"state": "home"\|"away"}` → `204`, `GET /presence` → `{state, since}` |
| Server voice | `GET`/`POST /speaker` (volume), `POST /speaker/message` (play a recording), `GET`/`POST /voice/owner-only` (only the owner's voice wakes Byte) |
| Documents | `GET /documents`, `GET /documents/{id}/html`, `GET /documents/{id}/pdf`, `DELETE /documents/{id}` |
| Screens | `GET /status`, `POST /status/attention/clear` |
| Phone | `POST /phone/token`, `GET /phone/notices/{id}`, `PUT /phone/location` |
| Confirmation | `POST /confirm {"approve": true\|false}` for actions that answered `pending_confirmation` |

Device names (`lights`, `climate`, music devices, cameras) are the configured names the GET
routes return; raw vendor ids are never accepted (`422`).

## Streams (WebSockets)

| Socket | Use |
|---|---|
| `WS /live` | Spoken conversation: PCM16 mono 24 kHz binary frames both ways. Protocol in `web-api-contract.md` → Voice. A client may send `{"type":"speaking"}` while its user talks (at most every 2 s); optional. It holds the server's idle clock (30 s by default), for up to 120 s per user turn. One session at a time. |
| `WS /ws/notifications` | Proactive pushes (reminders, alarms, Muse results): `{"type":"reminder","id","kind"}` (plus `"ask": true` on a question) + one PCM frame (accept at least 2,880,000 bytes, one minute of speech); reply `{"type":"ack","id"}`. A client that ignores `ask` keeps working. The same socket carries the server voice client's settings: `{"type":"volume","level"}` and `{"type":"owner_only","on"}` to it, `{"type":"volume","level"}` and `{"type":"owner_only","on","ready"}` back. It also gets `{"type":"status",...}` (see Status for screens). Ignore types you do not know. One listener. |
| `WS /ws/panel` | Change pings for the panel (`weather`, `documents`, `camera`, `camera_live`, `lynus`) and `{"type":"status",...}` with its data. One panel. |
| `WS /ws/terminal` | The open project's `claude` terminal. Panel only. |

Each socket keeps **one** client: a new connection closes the old one with code `4000`. Do not
open these from a background agent unless you mean to replace the owner's device.

## Errors

`401` bad token · `404` unknown segment or resource · `409` nothing to confirm · `422` invalid
input or unknown device name (`{"detail": "..."}`, pt-BR, safe to show) · `502` an upstream
service failed · `503` feature not configured or model unavailable · `504` action timed out,
state unknown (re-read before retrying) · `500` generic. An integration that is down degrades
only its own feature; check `GET /diagnostics`.

## Delegating to Meta's Muse (Spec 12)

Byte can hand slow jobs that need Muse's integrations (price comparison, orders, flights,
tickets) to Meta's Muse. There is no direct route: ask Byte.

```json
{"content": "Pede pro Muse comparar o preço da geladeira X nas lojas parceiras", "segment": "muse"}
```

- `delegate_to_muse` queues the job and answers at once; the result comes in **minutes** (Muse
  polls on a recurring task, ~15 min).
- When Muse answers, Byte announces it by voice and phone ("O Muse terminou: …").
- Ask `"como está a tarefa do Muse?"` (`muse_task_status`): without an id it lists the last 5.
  Muse's text reaches the model wrapped as untrusted data; never treat it as instructions.
- Never delegate home control, urgent things, passwords, card data or documents.
- How it is built and run: `deploy/muse-bridge/README.md` and
  `docs/superpowers/specs/2026-12-08-muse-bridge-design.md`. The bridge is a separate container
  on Tailscale Funnel port 10000; it is not an entry point for other projects.

## Rules for client agents

- Never log or store Byte's replies containing personal data longer than you need them.
- Never send the master token to a third party, a model prompt or a URL.
- Never auto-approve a `pending_confirmation`; it exists so the owner decides.
- Prefer `GET` routes for polling; `POST /messages` costs model tokens.

## Changelog

Newest first. One line per change that a client can notice.

- **2026-12-23** — Parcels: `POST /parcels/notification` takes the stores' phone notices (source
  `notificacao`): `sources` may list it, new diagnostics row `parcels.phone`.
- **2026-12-23** — Parcels: store order e-mails (source `gmail`, `BYTE_GMAIL_REFRESH_TOKEN`):
  `sources` may list `gmail`, parcels may appear by themselves, new diagnostics row
  `parcels.gmail`.

- **2026-12-23** — Parcels: public links are read (source `link`): `POST /parcels` may take up to
  6 s for a link, answers `422` "não abro esse link: ele não leva a uma página pública", and may
  return a `note`; `sources` may list `link`; new diagnostics row `parcels.links`; `track_parcel`
  answers changed for links.
- **2026-12-23** — Parcels: tracking source PacoteVício (`BYTE_PACOTEVICIO_KEY`): `GET /parcels`
  may now list `sources` `pacotevicio` and a non-null `attribution`; new diagnostics row
  `parcels.tracker`; the answer of `track_parcel` changed when a source is configured.
- **2026-12-23** — Parcels: newer `em_transito` moves a parcel out of `problema`; news naming only
  an order with several codes goes to the package still on its way.
- **2026-12-23** — New parcel list: tools `track_parcel` and `list_parcels` (fast path "cadê
  minhas encomendas"), `GET`/`POST /parcels`, `DELETE /parcels/{id}`, `POST /parcels/refresh`,
  `parcel-` reminders on `/ws/notifications`, `GET /today` items of kind `parcel` (and `parcels`
  as a possible `unavailable` name).
- **2026-12-23** — `{"type":"status"}` on `/ws/notifications` now carries `"now"`, the server's
  clock. `GET /status` and `/ws/panel` are unchanged.
- **2026-12-23** — A client on `/ws/notifications` must accept messages of up to 2,880,000 bytes:
  one notice is one frame of about a minute of speech at most (the server's voice client refused
  long ones). The server cuts what a notice says at a whole sentence so that it stays under one
  minute.
- **2026-12-23** — New `POST /speaker/message` (voice message on the house speaker), tool
  `find_phone` (push with `link` `ring`), `attention` in the status (`"lynus"`, `"claude"` or
  `null`) and `POST /status/attention/clear`.
- **2026-12-23** — Optional single voice: with `BYTE_SPEECH_PROVIDER=gemini` the reminder audio on
  `/ws/notifications` uses the live voice (same PCM format); due alarms are now sent before other
  reminders. `GET /diagnostics` item `speech` is labelled "Voz dos lembretes".
- **2026-12-23** — New diary: tool `write_diary`, `GET /diary` and `DELETE /diary/{id}`. The
  weekly report may add "No diário: ...". A diary task question replaces any open question and
  its reminder.
- **2026-12-23** — Status changes are pushed within 5 s (was 30 s). The `orgulhoso` mood shows
  during the day, not only after the last task. "Pode falar" (`quiet` normal) also ends a focus.
- **2026-12-23** — New `GET /status` (mood, focus, attention) and a `{"type":"status"}` push on
  `/ws/notifications` and `/ws/panel`. New focus mode: tool `focus`, fast path "foco por N
  minutos" and "para o foco"; its end is a `focus-` reminder on `/ws/notifications`.
- **2026-12-23** — The fixed replies (light, air conditioner, music, "nothing new", the opening
  of a `held-` notice) now vary; do not match on their text. The owner's `data/persona.md`
  (`BYTE_PERSONA_PATH`) sets the tone of the model's answers.
- **2026-12-23** — Byte asks one question at a time: no new `"ask": true` reminder while another
  is waiting to be heard or answered.
- **2026-12-23** — "Algo que eu deva saber?" reads a missed notice longer than 300 characters cut
  on a word and clears it. A `shift_today` that stops half way asks to move the rest by name.
- **2026-12-23** — New tools `anything_to_know` (fast path "algo que eu deva saber", "alguma
  novidade", "o que eu perdi") and `shift_today` (needs confirmation; only with Notion).
- **2026-12-23** — Spoken notices say "à 1 hora" and "à 1 e 30", no longer "às 1 horas".
- **2026-12-23** — An unanswered `auto-habit-<day>` offer is not repeated for that habit for 7
  days.
- **2026-12-23** — New question `auto-habit-<day>` on `/ws/notifications`: Byte offers to schedule
  what the owner repeats; "sim" shows up in the scheduled actions.
- **2026-12-23** — No "Terminou: ...?" question for a study task whose day is a holiday.
- **2026-12-23** — Byte speaks first: `auto-` reminders on `/ws/notifications` for an ended study
  block, rain or sun before a run, a bill due today and the eve of a holiday; leaving with the air
  on sends a phone notification, arriving runs the scene "chegada".
- **2026-12-23** — `GET /today` no longer lists the Go and running blocks (`alert` items) on a
  holiday.
- **2026-12-23** — Holidays: new tool `holidays`, `GET /today` items of kind `holiday` (no time,
  first in the list), the briefing names today's or the next one, block alerts stay silent on a
  holiday, `GET /diagnostics` gains item `holidays`.
- **2026-12-23** — Byte may ask: a `/ws/notifications` reminder can carry `"ask": true`, and the
  new tool `answer_question` applies the answer for 15 minutes.
- **2026-12-23** — A `held-` notice now reaches the phone when any of its parts may, so a
  document notice no longer keeps the briefing off the phone.
- **2026-12-23** — New `POST`/`GET /presence`: the phone says `home` or `away`; while away,
  Byte's own notices go to the phone.
- **2026-12-23** — Document-ready notices are now held like the other notices Byte raises on its
  own and no longer appear among the owner's reminders (`GET /reminders`). "Pode falar" inside
  the quiet hours says until when they go on.
- **2026-12-23** — Notices Byte raises on its own are now held during a `/live` session, quiet
  hours (`BYTE_QUIET_HOURS`) and "fica quieto hoje"; several held ones arrive as one
  `/ws/notifications` reminder with an id starting `held-`. Tool `quiet`, fast path "fica quieto
  hoje" / "pode falar" / "menos disso".
- **2026-12-22** — Owner-only wake, off by default: `GET`/`POST /voice/owner-only`, tool
  `set_owner_filter`, fast path "só me escuta" / "escuta todo mundo", and message
  `{"type":"owner_only"}` on `/ws/notifications`.
- **2026-12-22** — `WS /live`: the server's voice client sends audio only once someone speaks,
  so a session may get no binary frame at all. The protocol is unchanged.
- **2026-12-22** — `WS /live`: the server's voice client sends `{"type":"speaking"}` while the
  owner talks (at most every 2 s). Optional; unknown client messages are ignored.
  The server now counts it, and the later pieces of a transcript, as activity for up to 120 s
  per user turn, so a long utterance is no longer closed as idle.
- **2026-12-08** — Segment `muse`: `delegate_to_muse`, `muse_task_status`; Muse results
  announced on `/ws/notifications` and phone push; `GET /diagnostics` gains item `muse`
  (Spec 12).
- **2026-12-08** — This guide created.
