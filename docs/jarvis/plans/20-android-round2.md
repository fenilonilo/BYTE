# Plan 20 — Android app: today, money, health, system diagnostics

`android/` (Kotlin/Compose + Glance widget; read `android/README.md` and the code first). It is
NOT tracked by git: edit it in place, keep the existing architecture (`Api.kt`, `Models.kt`,
tabs in `ui/`), style (`ui/Theme.kt`, `ui/Components.kt`) and security rules (Tailscale HTTPS
only, Keystore-sealed refresh token, biometric gate, `FLAG_SECURE`, no secrets in logs).
Never read or print `byte.secrets.properties` or `local.properties`.

Backend routes it uses (all exist on `byte-jarvis` after Plans 14, 17, 18, 19; read
`docs/web-api-contract.md`): `GET /today`, `POST /today/tasks/{id}/status`, `GET /today/card`,
`GET /weekly-report`, `GET /finance/summary|bills|cards`, `POST /finance/bills/{id}/pay` +
`/confirm`, `GET /health-exams/alerts`, `GET /server`, `GET /diagnostics`.

## Screens
- Início: a "Hoje" card — the timeline of today (time, icon, title, detail) with Feita /
  Mínima / Furou chips on tasks (optimistic update, rollback on error), "Card Go" / "Card
  corrida" / "Semana" buttons opening a bottom sheet with the text.
- Dinheiro: month summary on top, "Contas a pagar" with "Pagar" (server confirmation flow the
  app already uses for expenses), "Cartões" with limit bars.
- Saúde: a card (in Início or Dinheiro's sibling tab — pick what fits the current nav) listing
  exams out of range; hidden when the route is 404.
- Sistema: a screen reachable from Início/Configurações showing `/diagnostics` (status icon +
  word, label, reason, hint), pull-to-refresh with `refresh=1`, and the server summary; a badge
  on its entry when there are `error` items.
- Every new card handles 404 (hide), 5xx/timeout (inline unavailable state with retry) — one
  failing card never breaks the screen.
- Widget (optional, only if small): next item of today.

## Build and checks
`cd android && JAVA_HOME=~/Android/jdk ./gradlew testDebugUnitTest assembleDebug` must pass.
Add unit tests for the new JSON models/parsing and any pure helper (sorting, formatting).
Do not run `assembleRelease` (owner's signing). No emulator needed.
