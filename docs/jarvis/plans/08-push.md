# Plan 08 — Notifications on the phone (ntfy over Tailscale)

Goal: when the voice device is offline (owner away from home), reminders, alarms, the daily
briefing and Lynus' "task finished" still reach the owner's phone. Self-hosted on the server,
reachable through Tailscale — never a public service by default.

## Behaviour
- `PushPort.send(title: str, body: str, priority: str) -> None` with an ntfy adapter: HTTP POST
  to `BYTE_NTFY_URL` (e.g. `http://ntfy:80/byte` inside compose), optional
  `BYTE_NTFY_TOKEN` (Bearer), headers `Title`, `Priority`, `Tags`. 5 s timeout; failure logged
  (no content), never raised to callers. Unset URL → a no-op adapter.
- ReminderHub fallback: a due reminder that has NOT been pushed to a connected voice device
  within `BYTE_PUSH_AFTER_SECONDS` (default 60) is sent once to the phone (alarms with
  priority `urgent`, reminders `default`, calendar warnings `default`). After a phone push the
  reminder is removed (it was delivered); keep it if the push failed so the device still says
  it on reconnect. Track pushed ids so nothing is sent twice.
- Briefing (if `application/briefing.py` exists): when the scheduled briefing is created and no
  voice device is connected, also push its text.
- Lynus: when a Lynus task finishes or fails, push a one-line status (if Lynus exists in tree;
  find the finish point in `application/lynus.py`).
- A tool `notify_phone(text)` (segment `agenda`) so the owner can say "me manda isso no
  celular"; result `enviado`.

## Infrastructure (keep Tailscale-only)
- Add an `ntfy` service to `docker-compose.yml` (official `binwiederhier/ntfy` image, `serve`,
  config via env: `NTFY_BASE_URL`, `NTFY_AUTH_DEFAULT_ACCESS=deny-all`, cache file in a
  volume), bound to `127.0.0.1:2586` only; `api` reaches it as `http://ntfy:80`.
- Document in `docs/jarvis/ntfy.md`: create a user/token
  (`docker compose exec ntfy ntfy user add ...`, `ntfy token add`), expose it on the tailnet
  with `tailscale serve --bg --https=8443 http://127.0.0.1:2586`, subscribe in the ntfy Android
  app to `https://<host>.ts.net:8443/byte` with the token. Do not open it beyond the tailnet.

## Tests
Adapter request shape/headers/timeout/failure swallow; no-op adapter; hub fallback timing with
the injected clock (no push while device connected and acking; push once after the delay;
failed push keeps reminder); tool; compose file still valid YAML (`docker compose config` if
available, otherwise a YAML parse test is enough).
