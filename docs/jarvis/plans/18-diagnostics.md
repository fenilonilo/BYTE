# Plan 18 — Diagnostics, and a boot that never stops for an optional feature

Owner (2026-12-04): "se faltar uma env ou alguma ferramenta estiver indisponível quero o
diagnóstico disso, pelo Byte e visual, e a aplicação inteira não pode parar se algo estiver
indisponível."

## 1. Boot never stops (except security)
- Only `BYTE_API_TOKEN` (missing or < 32 chars) may stop the boot: it is the only guard of a
  service that drives devices. Everything else degrades.
- `load_settings()` (`app/config.py`): on `ValidationError`, collect the bad field names; if any
  is security-critical (`api_token`) raise `ConfigError` as today; otherwise rebuild `Settings`
  with those fields reset to their defaults (init kwargs override env), and keep a tuple of
  `ConfigIssue(field, env_name, message)` (message never contains the value). Same for the
  provider-key `model_validator`: it no longer raises; a missing key becomes an issue and the
  chat/live model is "unavailable".
- Chat/live without a usable model: `POST /messages` answers 503 with a pt-BR detail
  ("modelo indisponível: falta BYTE_OPENAI_API_KEY") — the local fast path still runs first;
  `WS /live` closes with a clear reason. Panel and control routes keep working.
- Every optional getter in `api/deps.py` and every lifespan loop in `main.py`: a constructor or
  start failure (bad URL, missing file, missing extra, unreadable token file, Postgres down) is
  caught, logged (`<feature>.unavailable`, reason class name only), recorded as an issue, and
  the feature is simply absent. Replace the two `raise ConfigError` in deps (embed/weather
  extras) the same way.
- Test: build the app (lifespan included) with a hostile env — invalid `BYTE_BLOCK_ALERTS`,
  `BYTE_WEEKLY_REPORT`, `BYTE_BRIEFING_DAYS`, `BYTE_TIMEZONE`, `BYTE_FINFLOW_TIMEOUT=abc`, unknown
  provider key missing, nonexistent `BYTE_PLANS_DIR`/`BYTE_ROUTINE_PATH`/Piper model/Google token
  file, unreachable URLs — `GET /health` is 200, `/api/v1/state` answers, `/diagnostics` lists
  each problem. And one test that a short `BYTE_API_TOKEN` still refuses to boot.

## 2. Diagnostics service
- `application/diagnostics.py`: `Diagnostics` runs a list of checks concurrently, each with a
  5 s timeout, caches the result 60 s (`refresh=True` bypasses). A check returns
  `Check(key, label, area, status, reason, hint)`; `status` ∈ `ok` | `off` (not configured: the
  owner chose not to use it) | `degraded` (works partly, e.g. 1 of 2 lamps) | `error`
  (configured but failing). `reason` is short pt-BR ("token recusado (401)", "tempo esgotado",
  "falta BYTE_SAUDE_PASSWORD"); `hint` names env vars or the doc to read
  (`docs/jarvis/saude.md`). Never secrets, never values.
- Checks (reuse ports, cheap read-only calls): model provider (keys present; no paid call),
  lights (Tuya devices + status), climate (ThinQ), music (Spotify playback state), Google
  Calendar (today's events), Google Tasks (lists), Notion (this week's tasks), FinFlow (cached
  categories), Saúde (summary), weather (current), Piper (model file loads), phone push (ntfy
  configured), Postgres (`SELECT 1` via the knowledge store if configured), day plans
  (`BYTE_PLANS_DIR` readable; writable → otherwise `degraded` "só leitura"), host status
  (snapshot fresh), schedules (briefing, nudge, block alerts, weekly report: configured/off),
  plus every `ConfigIssue` from §1 as `error` "configuração inválida: BYTE_X".
- Route `GET /api/v1/diagnostics?refresh=1` → `{checked_at, ok, items:[{key,label,area,status,
  reason,hint}]}` (document in `docs/web-api-contract.md`).
- Tool `diagnostics()` (segment `home`): "Tudo funcionando." or "Com problema: Notion — token
  recusado; Saúde — falta BYTE_SAUDE_PASSWORD. Desligados: FinFlow." (≤ 400 chars). Fast path
  (`application/fast_path.py`): "diagnóstico", "o que está fora do ar", "status do sistema" →
  this tool without the model.
- Phone: a lifespan loop every 10 min pushes each NEW `error` once (ntfy, like Plan 17's
  `run_server_alerts`; reuse its dedupe idea); `off` never alerts.

## 3. Panel (visual)
- Configurações view gets a "Diagnóstico" section first: one row per check with an SVG status
  icon + word (not colour only), label, reason, hint in `mono`; "Verificar de novo" button
  (`refresh=1`); `off` rows collapsed under "Desligados (n)". Mock data in `api.js` with a mix
  of statuses.
- The header "Servidor ok" chip becomes "Sistema": "Sistema ok" or "2 problemas" (from
  diagnostics; server problems are included); click/Enter opens Configurações → Diagnóstico.
- Sections whose integration is `error`/`off` already show their own unavailable state; leave
  them, but add the diagnostic reason to that state's text when available.

## Tests
Config degradation matrix, critical token, deps getters failing, each check (ok/off/error/
timeout) with in-memory/fake adapters, cache and refresh, route, tool text, fast path, alert
dedupe. JS: `node --check`; a pure helper test if you add one.
