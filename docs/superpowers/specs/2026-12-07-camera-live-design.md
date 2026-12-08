# Camera live view + PTZ (Spec 11) — design

> Owner feature, 2026-12-07. Builds on Spec 10 (`2026-12-07-camera-snapshot-design.md`), which
> listed live video as its rejected approach C, "a later spec". Cameras are out of scope in
> `CLAUDE.md`; the owner override (2026-12-04) sanctions them. Server work (backend, deploy) is
> done on the server; the panel view (`frontend/`) and the app screen (`app/`) on the PC.

## Intent and why

The owner wants to **watch a home camera live** — on the web panel and on the Android app, at
home and away over Tailscale — and **move it** (pan/tilt/zoom) while watching, and take a
**still frame** on request. A live view opens **only when the owner asks** ("Byte, abre a câmera
do Portão"); the viewer shows "Conectando…" until video arrives. A small delay is fine. AI
analysis of the still frame is a future feature, not this spec; keeping the frame server-side
(Spec 10's snapshot) leaves the door open for it.

## Goals

- Live video, on demand, in the panel and the app, over the LAN and Tailscale, sub-second delay
  (WebRTC, owner's choice).
- PTZ while watching: hold an arrow to move, release to stop; zoom in/out. Also by voice/chat
  ("vira o Portão pra esquerda").
- Still frame from the live view: the existing server-side `camera_snapshot` (full resolution,
  stored as the camera's latest frame).
- Open/close by voice or chat, and close from a button in the viewer.

## Non-goals

- AI/vision analysis of frames (future spec; the frame already lands server-side).
- Recording, clips, motion detection, alerts.
- Camera audio and two-way audio (video only).
- PTZ presets ("vai pro preset 1") — the cameras expose 128 slots, 1–2 in use; later.
- Watching two cameras at once.

## Anti-goals (failure even if it works)

- go2rtc's HTTP API reachable from anything but the `api` container (it can add `exec:` sources
  — command execution).
- A camera credential or RTSP URL in a log, a response body, the browser or the app.
- Video bytes passing through Byte's Python code (Byte only relays the SDP text).
- go2rtc or a camera being down stalling boot, chat, the panel or another tool.
- A camera that keeps moving after the owner lets go (lost "stop", dropped connection).
- The model naming an IP, an RTSP URL or a raw PTZ vector; it names a configured camera and a
  direction word.

## Constraints

- Hexagonal rules in `CLAUDE.md`: ports are `ABC` + `@abstractmethod`; go2rtc HTTP code lives in
  its own adapter package; vendor errors wrapped in `DomainError` subclasses (`__cause__` kept).
- `pyright --strict`, `ruff`, coverage ≥ 80%. No `print()`. Log camera name, action, status,
  duration — never URLs, SDP or credentials.
- Rule 11 (resilience): every go2rtc/camera call has a short bounded timeout; failures stay in
  the camera feature and show in `/diagnostics`.
- Port 8555 (TCP+UDP) published for WebRTC media — **owner approved 2026-12-07**, an exception
  to "only Caddy is published". The router has no port forward, so it is LAN + tailnet only.
- Facts verified 2026-12-07 on both cameras (`Área do Fundo` 192.168.0.47, `Portão`
  192.168.0.213): ONVIF profiles `000` (H.264 1920×1080 / 2304×1296), `001` (H.264 704×576),
  `002` (JPEG); `GetStreamUri` → `rtsp://<ip>:554/user=…&password=…&…onvif=0.sdp?real_stream`
  (credentials in the URL) — **the same URI for `000` and `001`**, so the SD stream URL must be
  found by hand (XiongMai usually `…&channel=1&stream=1.sdp`) and checked before relying on it; PTZ service `/onvif/ptz_service` with
  `ContinuousPanTiltVelocitySpace` + `ContinuousZoomVelocitySpace`; owner confirms both
  physically move. Server LAN IP `192.168.0.44`, Tailscale IP `100.78.231.62`.
- Correction 2026-12-08: the profiles report H.264 but both cameras stream **H.265 only**
  (encoder mask 0x100; DVRIP refuses H.264 with `Ret 606`). By the owner's call go2rtc
  re-encodes to H.264 (`ffmpeg:<rtsp>#video=h264`, libx264 superfast/zerolatency, video only,
  no audio). Measured on the server (Ryzen 3 3200U, no AMD VA-API driver in the image): HD
  2304×1296 ~12 fps ≈ 75% of one core, only while someone watches. go2rtc still refuses
  `exec:` sources and ffmpeg `#raw` through its API (400).

## Approaches considered

- **A — go2rtc sidecar, Byte in front (chosen by the owner).** go2rtc pulls RTSP and serves
  WebRTC with H.264 passthrough (no transcode, low CPU), connecting to the camera only while a
  viewer is attached. Byte owns auth, signaling relay, PTZ (ONVIF) and snapshots. Cost: a new
  container and a published media port.
- **B — MediaMTX instead of go2rtc.** Same shape; heavier config, no gain for two cameras.
- **C — WebRTC in Python (aiortc) inside `api`.** No extra container, but Python handles video,
  CPU-heavy at 2304×1296, much more code. Rejected.

## The how (decided)

### Flow

1. Owner asks Byte (chat, voice, panel, app). The model calls `open_camera_live(camera)`.
2. Byte sets the **live state** (`{camera, quality}`; one at a time, a new one replaces the old)
   and pushes `{"type":"camera_live"}` on `/ws/panel`. Reply: "Abrindo <camera> no painel."
3. The viewer (panel/app) reads `GET /cameras/live`, shows "Conectando…", creates an
   `RTCPeerConnection` (recvonly video), and sends its SDP offer to
   `POST /cameras/{name}/webrtc`. Byte relays it to go2rtc and returns the SDP answer.
4. Media flows straight between go2rtc (port 8555) and the viewer. go2rtc opens the RTSP pull
   on the first viewer and drops it when the last one leaves.
5. PTZ: arrows call `POST /cameras/{name}/move`; release calls `POST /cameras/{name}/stop`.
6. Snapshot button: `POST /cameras/{name}/snapshot` runs `camera_snapshot` through `ToolRunner`
   (Spec 10 path: stored as latest frame, `{"type":"camera"}` push).
7. Close: the viewer's ✕ calls `DELETE /cameras/live`, or the model calls
   `close_camera_live()`; both clear the state and push `{"type":"camera_live"}`. The viewer
   closes its peer connection on that push.

### go2rtc service (`docker-compose.yml`, server)

- Image `alexxit/go2rtc`, version pinned; config `deploy/go2rtc.yaml` (read-only mount).
- Bridge network (not `host`). API `:1984` **not published**, reachable only as
  `http://go2rtc:1984` from `api`; restrict it with go2rtc's `api.allow_paths` to the stream and
  WebRTC endpoints Byte uses (verify the option in the pinned version; if absent, the
  network isolation alone is the guard — record that).
- No `exec`, `ffmpeg` or `echo` sources in the config; RTSP/WebRTC/API modules only, RTSP
  server `:8554` disabled or unpublished.
- `webrtc.listen: ":8555"` and `webrtc.candidates: [192.168.0.44:8555, 100.78.231.62:8555]`,
  fed from env (`BYTE_WEBRTC_CANDIDATES`) so the IPs are not hardcoded. Ports `8555:8555/tcp`
  and `8555:8555/udp` published on all host interfaces (binding to the Tailscale IP fails at
  boot if `tailscale0` comes up after Docker; media is DTLS-SRTP and useless without the
  authenticated SDP exchange).
- Stream sources **are registered by Byte at runtime** (go2rtc API, one HD and one SD stream per
  camera; HD from `GetStreamUri` on profile `000`, SD from the verified substream URL), so credentials live only in Byte's
  `BYTE_CAMERAS`. Byte (re)registers lazily before relaying an offer, so a go2rtc restart heals
  itself. Stream keys are opaque (`cam0_hd`, `cam0_sd`), never the owner's names.

### Ports and adapters (server)

- `CameraPort` (Spec 10) gains PTZ: `move(name, pan, tilt, zoom)` (velocities in −1..1) and
  `stop(name)`. The ONVIF adapter sends `ContinuousMove` / `Stop` on profile `000`.
  **Safety net in the adapter:** every `move` uses ONVIF `Timeout` ≈ 1 s, so the camera stops by
  itself if the `stop` or the viewer is lost; a held arrow re-sends `move` every ~500 ms.
- New `LiveVideoPort` with `answer(name, quality, sdp_offer) -> sdp_answer`; adapter
  `adapters/go2rtc/` (aiohttp, ~5 s timeout) registers the stream if missing and relays the
  offer. Errors → `CameraUnavailableError` / new `LiveVideoUnavailableError`. Its in-memory
  fake answers a canned SDP for tests. Its stream URIs come from the ONVIF adapter
  (`stream_uri(name, profile)`) through the composition root, not from the model.
- Live state: a tiny `CameraLiveState` singleton (`lru_cache` in `api/deps.py`), in memory,
  `{camera, quality, opened_at} | None`.

### Tools (segment `cameras`)

| Tool | Does | Confirmation |
|---|---|---|
| `open_camera_live(camera, quality="auto")` | sets live state, pushes `camera_live` | no |
| `close_camera_live()` | clears it, pushes `camera_live` | no |
| `move_camera(camera, direction, amount="pouco")` | `direction` ∈ esquerda/direita/cima/baixo/zoom_in/zoom_out; `move` for 0.5 s (`pouco`) or 1.5 s (`muito`), then `stop` | no — owner's rule: physical toggles run at once |
| `camera_snapshot(camera)` | Spec 10, unchanged | no |

Unknown camera → the tool lists configured names. Camera or go2rtc down → "Câmera <x>
indisponível agora."

### API (server, `/api/v1`, bearer like every route)

| Route | Body / response |
|---|---|
| `GET /cameras/live` | `{live: {camera, quality} \| null}` |
| `DELETE /cameras/live` | runs `close_camera_live` via `ToolRunner`; `204` |
| `POST /cameras/{name}/webrtc` | `{sdp, quality: "hd"\|"sd"}` → `{sdp}`; `404` unknown camera, `503` go2rtc/camera down |
| `POST /cameras/{name}/move` | `{pan, tilt, zoom}` floats −1..1 (`422` outside) → `204` |
| `POST /cameras/{name}/stop` | `204` |
| `POST /cameras/{name}/snapshot` | runs `camera_snapshot` via `ToolRunner`; `{message}` |

`{name}` is the configured name, URL-encoded (names carry spaces and accents). Contract goes
into `docs/web-api-contract.md` with the rest. `/diagnostics` gains a go2rtc check (reachable /
not). Viewers that cannot open `/ws/panel` (the app) read `GET /cameras/live` after each of their
own chat/voice turns and on resume.

### Viewers (PC)

- **Panel (`frontend/`)**: a camera overlay opened by the `camera_live` push. States:
  "Conectando…" → video → "Câmera indisponível" (with retry). Controls: four arrows (hold to
  move, release/leave/blur to stop), zoom ±, 📸 snapshot, HD/leve toggle, ✕. Plain
  `RTCPeerConnection`, no library.
- **App (`app/android/`)**: a camera screen hosting the same WebRTC page logic in the existing
  WebView pattern (Android WebView supports WebRTC), or native — the PC session's call. Default
  quality `sd` (mobile/Tailscale), panel default `hd`.

## Left to the builder

- Exact go2rtc version and the stream-registration API call; whether `allow_paths` exists there.
- `quality="auto"` mapping (proposal: panel → `hd`, app → `sd`, by the request's `client`).
- Velocity values for voice moves (proposal: 0.5) and the hold-to-move resend interval.
- Panel/app layout details (PC session).

## Calls made without the owner (check these)

- Video only, no camera audio.
- One live view at a time; opening another replaces it.
- No auto-close timer: the view lives until closed (✕, voice, or the viewer leaving — go2rtc
  then drops the camera pull by itself).
- No confirmation for moving a camera.
- Port 8555 published on all host interfaces (not only LAN + Tailscale IPs), reason above.
- App default `sd`, panel default `hd`.
