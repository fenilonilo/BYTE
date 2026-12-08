# Byte for Android

Native client (Kotlin, Jetpack Compose, Glance widget) for the Byte API
(`docs/web-api-contract.md`). It reaches the home server only over the Tailscale VPN, over HTTPS.

## What it does

- Tabs: Início (weather, house summary, reminders), Casa (lights, air conditioner, Câmeras:
  last snapshot, snapshot button, live view over WebRTC in a WebView with a hold-to-move pad), Música
  (now playing, devices, search, playlists), Agenda (events, reminders and alarms), Gastos
  (month total by category, new expense).
- The atom button (the web panel's Fe-56 iron atom, `assets/atom`, copied from `frontend/`) opens Byte: text chat (`POST /messages`, same `conversation_id` across
  launches) and spoken conversation (`WS /live`, PCM16 mono 24 kHz, half-duplex, platform echo
  canceller).
- Location, only while the app is open: on opening and when you talk or type to Byte, the app
  sends where the phone is (`PUT /phone/location`, the phone's own geocoder names the place).
  Byte answers "onde estou?" and "como tá o tempo aqui?". No background location.
- Home-screen widget: home weather, the first two lamps, the air conditioner and play/pause.
  It refreshes every 30 min, after every tap, and with its ⟳ button.
- Live camera (Spec 11): the app has no `/ws/panel`, so it reads `GET /cameras/live` after each
  chat or voice turn and on resume; a view Byte opened shows full screen (quality `sd` unless the
  server says `hd`). The WebView page only makes the SDP offer; Kotlin posts it with the token.
- Confirmations (`DELETE /agenda`, `POST /finance/expenses`) come from the server and show
  as a dialog. They are never decided in the app.

Left out on purpose: the projects terminal, Lynus, and the "Ei Byte" wake word. They stay in the web panel.

## Security

- **Sign-in (Spec 8).** You type `BYTE_API_TOKEN` once. The app trades it for a device
  session and then forgets it. The refresh token is sealed with AES-256-GCM. The key lives
  in the Android Keystore and never leaves it. Access tokens live only in memory.
- **Transport.** HTTPS only, no cleartext, system CAs only. The Tailscale certificate for
  `*.ts.net` is public, so nothing needs pinning or a custom CA.
- **No token in a URL.** `/live` gets the token in the `Authorization` header.
- **App lock.** Opening the app asks for biometrics or the screen lock. It asks again after
  60 s in the background.
- **No leaks.** `FLAG_SECURE` keeps the screens out of screenshots and the recents preview.
  Backup and device transfer exclude the app's data.
- **"Sair" in the top bar** revokes this device's session on the server (`/auth/logout`).
- **The widget works without the app lock.** It is on the home screen of an unlocked phone,
  and it only switches lamps, the air conditioner and music.

## Server: expose the API on the tailnet

Do this once on the home server. It is tailnet only and is not exposed to the internet.
First turn on MagicDNS and HTTPS certificates in the Tailscale admin console. Then run:

```
sudo tailscale serve --bg --https=443 http://127.0.0.1:8000
```

In the app, the server is `https://<machine>.<tailnet>.ts.net`, for example
`https://server.tail000a86.ts.net`. Tailscale supplies the certificate and proxies
WebSockets. Caddy and the LAN setup do not change.

## Build

`provision.sh` signs the phone in ahead of time. It trades `BYTE_API_TOKEN` from `../../.env` for
a device refresh token and writes `byte.secrets.properties` (gitignored, mode 0600). The build
bakes the server address and that token into the APK. On first launch the app seals the token
in the Keystore and opens straight in, with no address or token to type. Without the file the
app falls back to the sign-in screen.

The APK file itself carries the token, so keep the APK private. If it leaks, revoke that
session: tap "Sair" in the app, or delete its entry from `data/devices.json`. Then run
`provision.sh` and build again.

```
cd app/android
./provision.sh
JAVA_HOME=~/Android/jdk ./gradlew testDebugUnitTest assembleRelease
adb install app/build/outputs/apk/release/app-release.apk
```

The release build is minified and signed with the debug key. That is fine for sideloading
onto your own phone. A real keystore is needed before any store.

The debug build (`assembleDebug`, package `dev.bytehome.app.debug`) is for the emulator only. It
talks to the API on the host loopback at `http://10.0.2.2:8000` in cleartext (allowed for that
address alone, in `src/debug`) and leaves screenshots on so the UI can be checked. Never install
it on a phone.
