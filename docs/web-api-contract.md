# Web control panel API contract

Base: `/api/v1`. JSON in, JSON out. Every route needs `Authorization: Bearer <token>`, where the
token is `BYTE_API_TOKEN` (devices, scripts) or a live access token from a device session
(missing/wrong = `401 {"detail": ...}`). Device sessions (Spec 8,
`docs/superpowers/specs/2026-11-19-device-sessions-design.md`): `POST /auth/login` with the master
token → `{access_token, refresh_token, expires_in}`; `POST /auth/refresh {refresh_token}` → a new
access token, same refresh (401 = sign in again); `POST /auth/logout {refresh_token}` → 204. The static UI (`frontend/`, served at `/` by Caddy, or by uvicorn with `--web`) is public and
holds no data. Chat stays `POST /messages` (unchanged).

Names (`lights`, `climate`, music `device`) are the configured device names returned by the GET
routes. Never send raw device or spreadsheet ids; an unknown name is `422`.

## Reads (never ask for confirmation)

| Route | Response |
|---|---|
| `GET /state` | `{lights: Light[]\|null, climates: Climate[]\|null, music: Music\|null, pending_confirmation: {summary}\|null, errors: string[]}`. A section whose adapter failed is `null` and its name is listed in `errors`. A single device that does not answer (unplugged, owner away) is still listed, with `available: false` and placeholder fields; that is not an error. |
| `GET /lights` | `{lights: Light[]}` |
| `GET /climate` | `{climates: Climate[]}` |
| `GET /music/state` | `Music` |
| `GET /music/devices` | `{devices: [{name, active, volume: int\|null}], default: string\|null}`. `default` is `BYTE_SPOTIFY_DEVICE`. An empty `devices` list is valid (Spotify closed everywhere), not an error. |
| `GET /music/search?q=<1-200 chars>&kind=track\|album\|playlist\|artist` (kind default `track`) | `{items: MusicItem[]}` |
| `GET /music/playlists` | `{items: MusicItem[]}` |
| `GET /agenda?date=YYYY-MM-DD` | `{events: Event[]}` |
| `GET /finance/expenses?year=2026&month=10` | `{expenses: Expense[], total_cents: int}` |
| `GET /finance/summary?year&month` | `{income_cents, expense_cents, balance_cents, pending_count, top: [{category, cents}]}`. 502 when the spreadsheet fails. |
| `GET /finance/bills?year&month` | `{bills: [{id, description, amount_cents, due}]}`, unpaid, soonest due first. |
| `POST /finance/bills/{id}/pay` | Asks confirmation like `POST /finance/expenses` (`/confirm` marks it paid). 404 when `id` is not one of this month's unpaid bills. |
| `GET /finance/cards?year&month` | `{cards: [{name, invoice_cents, due: date\|null, used_pct: float\|null}]}` |
| `GET /health-exams/alerts` | `{items: [{name, value, unit, ref_min, ref_max, day, flag}]}`: only out-of-range exams (`flag` `alto`/`baixo`). 404 when Saúde is not configured, 502 when it is down. Never logged. |
| `GET /weather` | `{is_home, home: {name, region, country, label}\|null, forecast: Forecast\|null, home_now: Current\|null, errors: string[]}`. `forecast` is the city the panel shows (home unless the owner asked Byte to show another); `home_now` is the home city's current weather, for the bar chip. Each fails on its own: `null` plus `"forecast"` / `"home"` in `errors`, still 200. |
| `GET /actions` | `{actions: [{id, tool, label, at, repeat}]}`, soonest first. Scheduled device actions (`repeat`: `none`, `daily`, `weekdays`, `weekends`); the model creates them with `schedule_action`, code fires them with no model call. |
| `GET /weekly-report` | `{text}`: the spoken week summary (Notion task counts and streak, running, money, next Monday), composed in code, no model call. |
| `GET /briefing` | `{text}`: the spoken day summary (greeting, today's holiday or the next one within 7 days, weather, agenda, reminders, Notion tasks), composed in code, no model call. Parts that fail are left out. |
| `GET /server` | `{ok, summary, problems: string[]}`: health of the host (containers, disks, memory, backup, Tailscale) from the snapshot `deploy/host-status` writes. `404` when `BYTE_HOST_STATUS_PATH` is unset; an unreadable or stale snapshot is `ok: false`. No model call. |
| `GET /speaker`, `POST /speaker` | Volume of the server's own speaker (the voice client on the host). `GET` → `{linked, volume}` (`volume` 0–100 or null until the client reports it). `POST {volume: 0..100}` → `ActionSchema`; the server relays `{"type":"volume","level"}` on `/ws/notifications`, the client sets ALSA `Master` (mapped %, unmuted) and reports back the same message. `503` when no voice client is linked. |
| `POST /speaker/message[?now=true]` | Plays a recording on the house speaker. Body: raw PCM16 mono 24 kHz (`application/octet-stream`), 0.3 to 30 s; the client converts (the server checks only size and evenness). → `202 {id}`. `422` too short or odd, `413` too long, `429` five waiting, `503` no device linked. Held by quiet hours and focus unless `now=true`, always by a live conversation; dropped after 10 min. |
| `GET /status`, `POST /status/attention/clear` | `GET` → `{mood, focus_until, attention}` (`attention`: `"lynus"`, `"claude"` or null; fields in `byte-api.md`). `POST`, no body, clears `attention` and answers the same shape: call it once the owner has seen the mark. |
| `GET /voice/owner-only`, `POST /voice/owner-only` | "Only the owner's voice wakes Byte", stored by the server's voice client. `GET` → `{linked, on, ready}` (`ready`: a model was trained on the owner's voice). `POST {on: bool}` waits up to 2 s for the client's report → `ActionSchema`; `503` no voice client linked, `409` not trained yet, `504` state unknown (read `GET` again). The `detail` text is pt-BR, show it as is. |
| `POST /phone/token`, `GET /phone/notices/{id}` | Byte app notifications (Firebase). `POST {token}` registers the phone's FCM token (`^[A-Za-z0-9:_-]+$`, ≤ 4096) → `ActionSchema`. FCM carries only `{id, link, priority}`; the app fetches `GET /phone/notices/{id}` → `{id, title, body, priority, link}` (`link`: `document:<id>`, `agenda`, `system`, `ring` (find the phone) or null; last 50 notices, in memory). `404` unknown notice, `503` when Firebase is off. |
| `POST /presence`, `GET /presence` | The Byte app says whether the owner is home. `POST {state: "home"\|"away"}` → `204` (any other field `422`: no position is ever stored). Send it on each change, and repeat it every few hours while away: a report older than 24 h counts as home. `GET` → `{state: "home"\|"away"\|"unknown", since: datetime\|null}` (`unknown`: never reported or older than 24 h; `since`: when the state last changed). While away, notices Byte raises on its own go to the phone instead of the speaker. |
| `PUT /phone/location` | The Byte app reports where the phone is while it is open (on opening, and when the owner talks or types to Byte; at most every 2 min). Body `{latitude, longitude, name?, region?, country?, address?}` (the phone names the place with its own geocoder; strings ≤ 80, address ≤ 200; unknown fields `422`) → `ActionSchema`. Only the last position is kept, in memory. Used by `where_am_i` and by `get_weather`/`show_weather` with `city: "aqui"`. |
| `GET /diagnostics?refresh=1` | `{checked_at, ok, items: [{key, label, area, status, reason, hint}]}`: one row per integration and schedule, plus one `error` row per invalid setting (`key` `config.<field>`) and per feature that could not be built at boot. `status`: `ok`, `off` (not configured on purpose), `degraded` (works partly, e.g. 1 of 2 lamps) or `error` (configured but failing). `reason` is short pt-BR, `hint` names the env vars or the doc; never a secret or a value. Checks run concurrently (5 s each), cached 60 s; `refresh=1` bypasses the cache. `ok` is false while any item is `degraded` or `error`. No model call. |
| `GET /cameras` | `{cameras: string[]}`: names of the configured home cameras (`BYTE_CAMERAS`); empty list when none. |
| `GET /cameras/{name}/latest.jpg` | The latest snapshot of that camera, body `image/jpeg` (raw bytes; fetch with the bearer header, not an `<img src>` URL). `404` if the camera is unknown or no frame was captured yet. A snapshot is taken only when the owner asks Byte (`camera_snapshot`); this route never triggers one. Same auth as every route. |
| `GET /cameras/live` | `{live: {camera, quality} \| null}`: the one live view the owner asked for (`quality` is `auto`, `hd` or `sd`; `auto` = the viewer picks: panel `hd`, app `sd`). Spec 11. |
| `DELETE /cameras/live` | Closes it (runs `close_camera_live` through `ToolRunner`); `204`, also when nothing is open or live video is off. |
| `POST /cameras/{name}/webrtc` | `{sdp, quality: "hd"\|"sd"}` (SDP offer, recvonly video, 1–20000 chars) → `{sdp}` (answer). The offer must accept H.264 (the server re-encodes the cameras' H.265; no audio track). Media then flows straight from the server's port 8555 (UDP/TCP; candidates: LAN and Tailscale IPs). `404` unknown camera or live video off (`BYTE_GO2RTC_URL` unset), `503` camera or relay down, `422` bad body. |
| `POST /cameras/{name}/move` | `{pan, tilt, zoom}` velocities, each −1..1 (default 0, `422` outside) → `204`. Continuous move that the camera stops by itself after ~1 s: while an arrow is held, resend every ~500 ms. `404` unknown, `503` camera down. |
| `POST /cameras/{name}/stop` | Stops the move; `204`. Send it on release, pointer leave and blur. |
| `POST /cameras/{name}/snapshot` | Runs `camera_snapshot` through `ToolRunner`: `{message}`; the frame then arrives like any snapshot (`{"type":"camera"}`). `404` unknown camera. |
| `GET /memories` | `{memories: [{id, text, created_at}]}`, newest first: the facts Byte remembers about the owner (`BYTE_MEMORY_PATH`). |
| `GET /diary?days=30` | `{entries: [{id, at, text, summary}]}`, newest first, at most 200: the owner's diary (`days` 1 to 366, else `422`). Private: show it only behind the device's own lock. |
| `GET /lists` | `{lists: [{title, items: [{id, title}]}]}`: every Google Tasks list with its open items (in-memory "compras" and "tarefas" without Google credentials). |
| `POST /lists/{title}/items` | `{items: "leite, café"}` (comma or " e " separated). Adds the ones not already open; message like `compras: +leite`. Unknown list is `422`. |
| `POST /lists/{title}/items/{id}/done` | none. Checks the item off; unknown list or item is `404`. |
| `GET /scenes` | `{scenes: string[]}`: names of the saved scenes (`BYTE_SCENES_PATH`), empty when none. |
| `GET /today` | `{date, items: TodayItem[], unavailable: string[]}`: the day's timeline (the holiday, calendar events, Notion tasks, owner reminders and alarms, scheduled actions, configured block alerts, unpaid bills due today, parcels arriving today), sorted by time with untimed items first (a `holiday` before all). Sources are read concurrently; one that fails is left out and named in `unavailable` (`holidays`, `calendar`, `reminders`, `actions`, `bills`, `notion`, `parcels`), still 200. A `parcel` item (out for delivery or promised today) has no time; `detail` is its status in pt-BR. No Notion configured: no tasks, nothing listed as unavailable. |
| `GET /today/card?front=go\|corrida` | `{front, text}`: the spoken card of the day from the plan file (same text as the `today_card` tool). `text` says there is no card when the day has none. `503` without `BYTE_PLANS_DIR`, `502` when the plan file is unreadable, `422` for another `front`. |
| `GET /documents` | `{documents: [{id, title, status: "queued"\|"working"\|"ready"\|"failed", created, reason, has_pdf}]}`, newest first: the documents Claude writes on the host (`BYTE_DOCS_DIR`). `503` `Documentos não configurados` when unset, `502` when the folder is unreadable. |
| `GET /documents/{id}/html` | The ready document's `index.html` as `text/html; charset=utf-8`, with `Content-Security-Policy: sandbox` and `X-Content-Type-Options: nosniff` (it is model-written HTML: render it only in a sandboxed viewer). `id` is 12 lowercase hex chars (`422` otherwise); `404` when unknown or not ready; `503`/`502` as above. |
| `GET /documents/{id}/pdf` | The ready document's `documento.pdf` as `application/pdf`, same headers. `404` when it has no PDF. |
| `DELETE /documents/{id}` | none → `204`. `404` unknown, `409` while Claude is still writing it. |
| `GET /reminders` | `{reminders: Reminder[]}`, soonest first. Calendar warnings (the agenda shows the events) and the notices Byte makes itself (`auto-`, `held-`, briefing, block alerts, ...) are left out. A reminder stays listed after its time until the device has played it and acked. |

```
Light    {name, available, power, mode: "white"|"colour"|"scene"|"music", brightness 1-100,
          color_temperature 0-100, color: {hue 0-360, saturation, brightness},
          timer_seconds, do_not_disturb}
Climate  {name, available, power, mode: "cool"|"dry"|"fan"|"auto", target_temperature, current_temperature,
          fan_speed: "auto"|"low"|"mid"|"high"|"nature", swing, power_save, display_light,
          has_error}
Music    {playing, item: MusicItem|null, progress_ms, duration_ms, volume 0-100, shuffle,
          repeat: "off"|"track"|"context", device}
MusicItem {uri, name, kind, artist}
Event    {id, title, start (ISO 8601), duration_minutes}
TodayItem {time: "HH:MM"|null, kind: "holiday"|"event"|"task"|"reminder"|"alarm"|"action"|"alert"|"bill", title, detail: string|null,
          status: string|null, id: string|null}  (a task's id is its Notion page id)
Expense  {amount_cents, category, description, date (YYYY-MM-DD)}
Reminder {id, text, at (ISO 8601), kind: "lembrete"|"alarme"}
Forecast {place: {name, region, country, label}, current: Current,
          hours: [{time (ISO 8601, the place's own offset), temperature, rain_chance 0-100,
                   condition, is_day}] (24, from the current hour),
          days: [{day (YYYY-MM-DD), condition, low, high, rain_chance 0-100}] (7, today first)}
Current  {temperature, feels_like, humidity, wind_kmh, condition, raining, is_day}
condition: "clear"|"partly_cloudy"|"cloudy"|"fog"|"drizzle"|"rain"|"storm"
```

## Parcels

`Parcel`: `{id, label, product, store, order, code, url, status, eta, updated, delivered_at, note,
sources: string[]}`. Show `label`, else `product`, else `store`. `product`, `store` and `note` come
from outside: render as text, never HTML. Any text field may be `""`; `eta` is `YYYY-MM-DD` or
null, `updated` (last news) and `delivered_at` are ISO 8601 with offset. `status`: `pedido`,
`enviado`, `em_transito`, `saiu_para_entrega`, `entregue`, `problema`, `desconhecido`.

| Route | Body / response |
|---|---|
| `GET /parcels` | `{items: Parcel[], sources: [{name, ok, checked_at}], attribution: {text, url}\|null}`. Closest to arriving first; delivered ones for 14 days. `sources` lists only configured ones (`pacotevicio` when its key is set, `gmail` when the read-only mail login is set, `link` when there is a chat model, `notificacao` once the phone sent a first notice, `checked_at` being the last one): `ok: false` means the last reading failed (also while it rests, is refused or out of budget), `checked_at` is the last good one (null before the first). `attribution` is `{"text": "Rastreio fornecido por PacoteVicio.dev", "url": "https://pacotevicio.dev"}` while that source is configured, else null. When it is not null, every screen that shows parcels must show `text` as a link to `url`. |
| `POST /parcels` | `{value, label?}` (`value` up to 2000: a tracking code or an `https` link; `label` up to 80) → `200 Parcel`. The same code or link again returns the same parcel (a new `label` replaces the old). A link is read once before the answer (up to 6 s); when its page cannot be read the parcel is listed and `note` says why ("não consigo ler essa página" or "essa página pede login"), in this answer only. `422` `{"detail": "isso não é um código de rastreio nem um link https"}`, `"não abro esse link: ele não leva a uma página pública"` or `"a lista de encomendas está cheia (200); apague alguma antes"`; a body out of shape or length is `422` with FastAPI's `detail` list. |
| `DELETE /parcels/{id}` | `204`. `404` `{"detail": "Encomenda não encontrada"}`. |
| `POST /parcels/notification` | `{store, title, text, at}`: a notice of a store's app, forwarded by the phone. `store` is `"amazon"`, `"mercadolivre"` or `"magalu"`; `title` up to 200 and `text` up to 500 characters (either may be `""`); `at` is when the phone got it, an ISO 8601 string with offset, at most 24 h old and 5 min ahead. All four fields required, no others. `204` whether or not it was understood. `429` `{"detail": "muitos avisos; espere um pouco"}` after 60 in an hour. `422` `{"detail": "aviso fora do formato"}` or `"aviso fora do prazo"`; the input is never sent back. |
| `POST /parcels/refresh` | No body. Reads every source now (up to 30 s) and answers like `GET /parcels`; a source keeps its own intervals (PacoteVício asks one code at most every 6 h, 2 h while out for delivery but not waiting for pickup, 12 h when not found), so it may read nothing new. `429` `{"detail": "acabei de atualizar; espere um minuto"}` within a minute of the previous one. |

All five need the token (`401`) and answer `500` when the parcel file cannot be read or written
(it is then left untouched). None asks confirmation.

## Actions

All send only the fields to change (omit the rest; unknown fields are `422`).

| Route | Body |
|---|---|
| `PATCH /lights/{name}` | `{power?, brightness?, color_temperature?, hue?, saturation?, timer_minutes?, do_not_disturb?}` |
| `PATCH /climate/{name}` | `{power?, mode?, target_temperature? (18-30, whole degrees), fan_speed?, swing?, power_save?}` |
| `POST /music/play` | `{uri?, device?}`. `uri` must come from `/music/search` or `/music/playlists`; omit to resume. |
| `POST /music/device` | `{name}`. Transfers playback to a device from `GET /music/devices` (case-insensitive). Keeps playing only if it was playing. Returns `Action` (`done`). Unknown name: `422 {"detail": "Aparelho desconhecido: <name>"}`. Raw ids are never accepted. Drops any pending confirmation like other actions. |
| `POST /music/control` | `{paused?, volume?, shuffle?, repeat?, skip?: "next"\|"previous"}` |
| `POST /agenda` | `{title, start (ISO 8601), duration_minutes (>0)}` |
| `DELETE /agenda/{event_id}` | none. Always asks confirmation. |
| `POST /finance/expenses` | `{amount_cents (>0), category, description, date}`. Always asks confirmation. |
| `POST /scenes/{name}/run` | none. Runs every step at once; message like `cena boa noite: 2 ok, falhou: set_climate`. Unknown or ambiguous name is `422`. Never asks confirmation. |
| `POST /reminders` | `{text (1-200), at (ISO 8601, future), kind: "lembrete"\|"alarme"}`. A past time is `422`. |
| `DELETE /reminders/{id}` | none. Unknown id is `422`. |
| `DELETE /actions/{id}` | none. Cancels a scheduled action. Unknown id is `422`. |
| `DELETE /memories/{id}` | none. Forgets one fact at once, no confirmation. `204`; unknown id is `404`. |
| `DELETE /diary/{id}` | none. Forgets one diary entry at once, no confirmation. `204`; unknown id is `404`. |

Response (`200`), shape `Action`:

```
{"status": "done" | "pending_confirmation" | "cancelled", "message": string,
 "pending_confirmation": {"summary": string} | null}
```

- `done`: it ran; `message` is the human text of the result. Refetch the relevant GET.
- `pending_confirmation`: nothing ran. `summary` is generated by the server (for agenda deletes it names the event title, e.g. `Apagar o evento "Dentista"`); show it and offer
  Confirm / Cancel. Asks for: `DELETE /agenda/*`, `POST /finance/expenses` and
  `POST /finance/bills/{id}/pay`. Lights, climate and music
  never ask.

`POST /today/tasks/{id}/status` `{status: "Feita"|"Mínima"|"Furou"|"Planejada"}` → `204`. Checks a Notion task in (the panel's Hoje buttons; same write as the `checkin_task` tool, no confirmation, reversible in Notion). `422` for another status or a malformed id, `503` without Notion, `502` when Notion fails or does not know the page.

## Confirmation

`POST /confirm` with `{"approve": true | false}`.

- `true`: runs the pending action (`done`) or `409` if nothing is pending / it expired.
- `false`: drops it (`cancelled`).

Rules (enforced by the server, same store as chat): one pending action for the whole panel;
it lives 60 s; **any other action request (PATCH/POST/DELETE) drops it** before the new one
is evaluated; it can only be confirmed through `/confirm`, never by re-sending the action.

## Errors

| Status | When |
|---|---|
| 401 | missing/invalid bearer token |
| 409 | `/confirm` with nothing pending or expired |
| 422 | invalid body/query, unknown device name or event id (`DELETE /agenda/{id}` checks it up front, nothing becomes pending), climate adjustment while the unit is off (turn it on first; a body with `power: true` plus settings is fine), tool refused (e.g. unknown music uri); `{"detail": string}` |
| 422 (music) | Device offline / no active device, for `POST /music/play`, `/music/control` and `/music/device`: the `detail` is ready to show, in pt-BR, e.g. `BatCaverna está offline no Spotify. Abra o Spotify nele e tente de novo.` (uses `BYTE_SPOTIFY_DEVICE`; without it: `Nenhum aparelho ativo no Spotify. ...`). |
| 500 | `{"detail": "Internal error"}` (also an upstream device/provider failing on a read) |
| 503 | `POST /messages` with no usable model (provider key missing): `{"detail": "modelo indisponível: falta BYTE_OPENAI_API_KEY"}`. The local fast path still answers before this. `WS /live` sends `{"type":"error","code":"model_unavailable","detail"}` and closes with 1011. |
| 504 | action timed out: `{"detail": "estado desconhecido: ..."}`. State unknown: re-read before retrying. |

## Voice (`WS /api/v1/live`)

Same socket and protocol as the ESP32 and the laptop client (spec §3, "Protocol"). The browser
cannot set `Authorization` on a WebSocket, and the token never goes in the URL, so the panel
authenticates with the **subprotocol**:

```js
new WebSocket('wss://<host>/api/v1/live', ['bearer', token]);  // Sec-WebSocket-Protocol: bearer, <token>
```

- Exactly two offered subprotocols, `bearer` first; the second is compared with
  `hmac.compare_digest` (same `token_matches` path as the header). The server accepts with the
  subprotocol `bearer` only, never echoing the token. Anything else closes before accept (the
  browser sees 1006 without `onopen`). The token must be made of token characters (letters,
  digits, `-_.~!#$%&'*+^|`), which `secrets.token_urlsafe` / hex tokens are.
- `Authorization: Bearer <token>` keeps working for the ESP32 and `voice/` (no subprotocol echoed).
- Client: first frame `{"type":"start","segment":"auto","conversation_id"?}` (the chat's id, so
  chat and voice share one conversation); mic audio is buffered (5 s cap) until `ready`; then
  PCM16 mono 24 kHz little-endian binary frames both ways (40 ms frames up). Events used:
  `ready`, `transcript {role, text}` (shown in the chat box), `interrupt` (flush playback, reply
  `{"type":"played","audio_end_ms"}`), `turn_done`, `error {code}`, `closed`. Optional client message: `{"type":"speaking"}` while the
  user talks, at most every 2 s (`voice/` sends it; unknown types are ignored); it holds the
  server's idle clock for up to 120 s per user turn. Close 4000 means
  another client took over: the panel says so and does not reconnect.
- Full duplex (`BARGE_IN = true` in `frontend/live.js`): the mic keeps streaming while Byte talks,
  relying on the browser's echo cancellation, so speaking over Byte interrupts it. With `false`
  the panel drops mic audio while Byte talks and for 0.3 s after.
  The panel closes the session 12 s (counted after Byte finishes speaking) after `ready` or `turn_done` with no speech; the server's own
  30 s idle and 10 min cap still apply.
- Wake word "Ei Byte" runs in the browser: `frontend/models/{melspectrogram,embedding_model}.onnx`
  (from the openwakeword package) + `ei_byte.onnx` (copy of `models/ei_byte.onnx`, retrain means
  re-copy), threshold 0.5, onnxruntime-web loaded from jsDelivr when "escuta ativa" is turned on.
  No audio leaves the browser until the wake word fires.
- **Secure context required** for the microphone: `http://127.0.0.1` / `localhost` work; a LAN
  address needs TLS (`https://` + `wss://`, see Safety in `CLAUDE.md`).

## Projects terminal (`WS /api/v1/ws/terminal`, Spec 4)

The panel marks itself so it alone gets `open_project` / `close_project`: `POST /messages` and
the `/live` start frame carry `"client": "panel"` (any other client omits it; an unknown value
is 422 / `bad_start`). Routing, not security: every client holds the same token.

- Auth like `/live` (header or `["bearer", token]` subprotocol). One panel at a time: a new
  connection closes the old one with 4000. Closed with 1008 when this server has no terminal
  (no `BYTE_PROJECTS`, no `claude` on `PATH`, or no pty extra — e.g. the Docker image).
- Server → panel: text `{"type":"state","project":"FinFlow"|null}` on connect and on every
  open, close or exit of `claude`; binary frames = raw terminal output. On connect with a
  project open, the scrollback (~256 KB) is replayed right after `state`.
- Panel → server: binary frames = keystrokes (UTF-8); text
  `{"type":"resize","cols":n,"rows":n}` (clamped to 2..500). Anything else is ignored; input
  with no project open is dropped.
- The `claude` process belongs to the server: closing or reloading the tab leaves it running.
  It starts in the project folder without any `BYTE_*` variable or provider key in its
  environment. Nothing typed or printed is logged.

## Lynus (Spec 5)

Lynus is a second agent (Google's coding model) that drives the open project's `claude` on its
own: it writes the prompts, **approves every permission request by itself**, reviews each reply
against the project's specs and plans, and stops when the task is done.

- Hand-over: the panel sends Byte `Quero passar uma tarefa para o Lynus.` (`POST /messages`,
  `client: "panel"`). Byte asks for the project and a short task, then calls `start_lynus`
  (panel only), which opens a **fresh** `claude` in that project (`--permission-mode default`).
- `GET /lynus` → `{phase, project, task, turns, notes: [{role, text, at}]}`. `phase`:
  `off | briefing | working | done | stopped | failed`; `briefing` is Lynus talking with the
  owner, `working` is Lynus on its own. `role`: `owner | lynus | system | claude` (`claude` =
  a prompt Lynus sent to Claude). Last 200 notes.
- `POST /lynus/messages {content}` (1–4,000 chars) → `202`. Lynus answers through a push.
  `409` outside `briefing`/`working`.
- `POST /lynus/stop` → `{phase}`. Drops autopilot and sends `Esc` to Claude. The terminal stays.
- `503` on every Lynus route when the server has no project terminal or no `BYTE_GEMINI_API_KEY`.
- `POST /claude/hooks` is **not** for the panel: only the `claude` process calls it, with its
  own per-session token. The owner token is refused there.

## Panel pushes (`WS /api/v1/ws/panel`, Spec 6)

- Auth like `/ws/terminal` (header or `["bearer", token]` subprotocol). One panel at a time: a
  new connection closes the old one with 4000 (do not reconnect after 4000 or 1008).
- Server → panel: text `{"type":"lynus"}` whenever Lynus's phase or notes change; reload
  `GET /lynus`.
- Server → panel: text `{"type":"weather"}` whenever the shown city changes — by `show_weather`
  from any client (panel chat, panel voice, the ESP32) or by `DELETE /weather/display`. No data:
  the panel reloads `GET /weather`. Reload it on every (re)connect too, so a change made while
  disconnected is not missed. Anything the panel sends is ignored.
- Server → panel: text `{"type":"camera"}` whenever a snapshot is captured. No name or data: the
  panel reloads `GET /cameras` and each `GET /cameras/{name}/latest.jpg`. Do the same on every
  (re)connect.
- Server → panel: text `{"type":"camera_live"}` whenever the live view opens, switches camera or
  closes (voice, chat, `DELETE /cameras/live`). The viewer reads `GET /cameras/live`: a view →
  show "Conectando…", create an `RTCPeerConnection` (recvonly video), `POST` the offer to
  `/cameras/{name}/webrtc` and play the answer's track; `null` → close the peer connection. The
  app, which holds no `/ws/panel`, reads `GET /cameras/live` after each of its own chat or voice
  turns and on resume. Camera names carry spaces and accents: URL-encode them in every path.
- `DELETE /weather/display` runs `show_weather` with no city through `ToolRunner` (back to home)
  and answers with the `GET /weather` body.
- Server → panel: text `{"type":"status","mood","focus_until","attention"}` on connect and when it
  changes: what every screen draws (also `GET /api/v1/status`; fields in `byte-api.md`).

## Notifications (`WS /api/v1/ws/notifications`): not for the panel

It has one listener, the server's voice client; connecting the panel or the app would take it
over (close 4000). Protocol in [`byte-api.md`](byte-api.md). A notice there may be a question
(`"ask": true`), and several held ones arrive as one with an id starting `held-`. Neither the
panel nor the app is told about a pending question: the phone only gets the notice's text, and
the owner answers through `POST /messages` or `/live` within 15 minutes.

## Music ducking during voice

While a `/live` session is open (from `ready` until it ends for any reason) the server lowers
Spotify to `BYTE_LIVE_DUCK_PERCENT` (default 20, `0..100`; `100` disables ducking) and restores
it afterwards. The panel does nothing: it only sees `volume` change in `GET /music/state`.

- Restored to the volume at session start, unless the agent set a volume during the session
  through `control_music` (voice or `POST /music/control`): that value wins.
- Skipped silently when nothing is playing, no device, volume already at or below the duck, or
  any music error (never fails the session). Restore is shielded from cancellation (socket drop,
  replacement with code 4000, timeout). A replacement session keeps the original volume.
- Expect `volume` to read ~20 while the mic session is open, and a short lag (Spotify ~1 s).

## Logs

`tool.failed` carries `reason`: `guard` (safety rule, e.g. lamp toggled twice, unknown music
uri), `offline` (no reachable playback device), `validation` (bad argument, unknown device or
event) or `upstream` (anything else, including vendor failures). No content is logged.

## Static UI

The panel is not served by the home server: it runs on the owner's devices and calls the
server address typed at sign-in (`frontend/server.js`); the API allows any CORS origin (bearer
token, no cookies). With `python main.py --web`, uvicorn mounts `../frontend` at `/` (public, `index.html` fallback) only when the directory exists.
Everything the UI shows must come from `/api/v1/*` with the token.
