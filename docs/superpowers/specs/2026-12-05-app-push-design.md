# Phone notifications inside the Byte app (Firebase)

Owner's call, 2026-12-05: ntfy's notifications and viewer were not liked. Notices must arrive as
notifications of the Byte Android app itself, like Claude's app when a task ends, and a tap opens
the thing (a finished document opens in the app's document viewer).

## Approaches

- **Firebase Cloud Messaging (picked).** Free, instant, no permanent notification, no battery
  cost. External Google service: accepted by the owner once told it is free. Only an opaque
  notice id crosses Google; the text is fetched from Byte over Tailscale.
- Own connection (foreground service + WebSocket over Tailscale): nothing external, but a fixed
  "Byte conectado" notification and some battery. Rejected by the owner.
- Periodic polling (WorkManager): 15 min to hours late. Not "like Claude".

## Design

- `PushPort.send(title, body, priority, link=None)`: `link` says what a tap opens:
  `document:<id>`, `agenda`, `system`, or nothing (home). Callers: document hub
  (`document:<id>`), reminder hub (`agenda`), server status and diagnostics (`system`); Lynus and
  `notify_phone` pass none. ntfy ignores it.
- `FirebasePush` adapter: keeps the last 50 notices in memory (`id, title, body, priority, link,
  at`) and the phone's FCM tokens in `data/phone-tokens.json` (newest 5). `send` stores the
  notice and sends each token a data-only, high-priority FCM v1 message `{id, link, priority}`.
  OAuth2 from the service-account key (RS256 JWT with pyjwt, both already in the image), token
  cached until 5 min before expiry. A token FCM calls unregistered is dropped. Never raises; True
  if at least one phone got it.
- On when `secrets/firebase.json` exists (`BYTE_FIREBASE_KEY`, default that path, mounted
  read-only from the repo's gitignored `secrets/`); else ntfy if configured; else off. A broken
  key degrades to off and shows in `/diagnostics`.
- Routes: `POST /phone/token {token}` registers the phone; `GET /phone/notices/{id}` returns
  the notice (404 unknown or expired, 503 when Firebase is off). Bearer auth like every route.
- Android 1.3: `ByteMessaging` service fetches the notice (8 s budget) and posts it on channel
  "Avisos" or "Alertas urgentes" (both high importance). Fetch failed: "Byte / Novo aviso.
  Toque para abrir." with the same link. Tap opens `MainActivity` with the link; after the usual
  unlock it goes to the document viewer, Agenda, System or Home. The app asks for the
  notification permission and registers its token on start and on `onNewToken`. Without
  `google-services.json` the build skips Firebase and the app runs without push.

## Non-goals

Browser notifications for the web panel; removing ntfy code (it stays as the fallback until the
owner turns it off).
