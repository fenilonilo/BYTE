# Camera snapshot (Spec 10) — design

> Owner feature, 2026-12-07. Cameras are listed out of scope in `CLAUDE.md`;
> the owner override (2026-12-04) sanctions this one. Backend-only work on the
> server; the panel/app view is a later PC-owned change.

## Intent and why

The owner has two IP cameras (XiongMai/ICSee firmware) and wants to see them
without the ICSee app. Byte grabs a **still frame** from a camera named in
plain words and shows it to the owner (web panel, later the phone). The model
never receives or analyses the image — it only triggers the capture and says
where the frame landed.

## Goals

- A `camera_snapshot` tool, segment `cameras`, that captures one JPEG from a
  named camera, stores it as that camera's latest frame, pushes a
  `{"type":"camera"}` event on `/ws/panel`, and returns a short pt-BR line.
- `CameraPort` + an ONVIF adapter that resolves the camera's snapshot URI and
  fetches the JPEG over plain HTTP (aiohttp), with a short bounded timeout.
- `GET /cameras` (configured names) and `GET /cameras/{name}/latest.jpg`.
- Resilient: a camera that is off, unplugged or slow makes the tool report it
  to the model and the panel; it never blocks boot or another feature.

## Non-goals

- Live/continuous video (approach B, go2rtc/WebRTC) — a later spec.
- Model vision, motion detection, object recognition.
- Recording, clip storage, PTZ, two-way audio.
- The panel "Câmeras" section and the Android screen — PC-owned, separate
  session. This spec stops at the backend contract they consume.

## Anti-goals (failure even if it runs)

- The model receiving the image bytes, or any CV below the API layer.
- The model naming a raw IP or camera id; it passes a configured **name** only.
- A camera outage stalling or erroring boot, chat, the panel or another tool.
- Storing the ICSee/admin password in code or logs.

## Constraints

- Hexagonal rules (`CLAUDE.md`): `CameraPort` is `ABC`+`@abstractmethod`;
  domain stays Pydantic-free (`CameraFrame` is a frozen slots dataclass); the
  ONVIF/HTTP vendor code lives only in its adapter package; vendor errors are
  wrapped in a `DomainError` subclass before crossing the port.
- `pyright --strict`, `ruff`, coverage ≥ 80%. No `print()`; use `LoggerPort`.
  Never log the snapshot URL (it carries a credential token) — log camera name,
  duration, status.
- Backend + deploy are server-owned; this session may edit them. `frontend/`
  and `app/` are PC-owned and out of this change.
- No ffmpeg: capture is a plain HTTP GET of the ONVIF snapshot URI. (Verified
  2026-12-07: `GetSnapshotUri` → `http://<ip>/webcapture.jpg?...` returns a
  JPEG, no RTSP, no transcode.)

## Approaches considered

- **A — ONVIF snapshot over HTTP (chosen).** Adapter calls ONVIF
  `GetSnapshotUri` (WS-UsernameToken digest), caches the URI per camera, GETs
  the JPEG. Pure aiohttp, no new container, no ffmpeg in the api image. Smallest
  complete path and it already works against both cameras.
- **B — RTSP + ffmpeg single frame.** Open the RTSP stream, grab one frame.
  Works, but needs ffmpeg in the api image and is heavier per call. Kept as a
  fallback only if a future camera lacks `GetSnapshotUri`.
- **C — live video in the panel (go2rtc/MediaMTX → WebRTC/HLS).** Rejected for
  now: extra container, real latency tuning, and the view is PC-owned. This is
  the future approach-B feature, not this spec.

## The how (decided)

**Domain** — `domain/camera.py`:
```python
@dataclass(frozen=True, slots=True)
class CameraFrame:
    camera: str          # configured name
    jpeg: bytes
    taken_at: datetime   # from the injected clock
```
Plus `CameraUnavailableError` and `UnknownCameraError` in
`domain/exceptions.py` (both `DomainError`).

**Port** — `ports/camera.py`:
```python
class CameraPort(ABC):
    @abstractmethod
    async def snapshot(self, name: str) -> CameraFrame:
        """One JPEG from the named camera. Raises UnknownCameraError,
        CameraUnavailableError."""

    @abstractmethod
    def names(self) -> tuple[str, ...]:
        """Configured camera names."""
```

**Adapter** — `adapters/onvif/`:
- Built from the configured camera list (name, host, onvif_port, optional
  user/pass). Unknown name → `UnknownCameraError`.
- `snapshot`: resolve the snapshot URI via ONVIF `GetSnapshotUri` once and cache
  it per camera (re-resolve if a later GET 401/404s); `aiohttp.ClientSession`
  GET with `timeout` ≈ 5 s; non-image or network error → `CameraUnavailableError`
  wrapping `__cause__`. ONVIF currently ignores auth; creds are sent when
  configured so the adapter keeps working if a camera starts enforcing.
- An in-memory `FakeCameraPort` (configurable frames / forced failures) under
  `tests/fakes/` for unit and contract tests.

**Latest-frame store** — the tool keeps each camera's most recent `CameraFrame`
so `GET /cameras/{name}/latest.jpg` can serve it. One small
`CameraFrameStore` singleton via `lru_cache` in `api/deps.py` (last frame per
camera, in memory, lost on restart — matches the conversation store's today).
`ponytail:` in-memory is enough until a persistence spec; a camera frame is
disposable.

**Tool** — `application/tools/cameras.py`, segment `cameras`:
- `camera_snapshot(camera: str)`: `port.snapshot(name)` → store the frame →
  push `{"type":"camera","name":<name>}` on `/ws/panel` → return
  `"Snapshot de <name> no painel."`. `UnknownCameraError` → list the names;
  `CameraUnavailableError` → `"Câmera <name> indisponível agora."`.
  `requires_confirmation = False` (read-only, not physical).

**API** — `api/`:
- `GET /cameras` → `{"cameras": ["<name>", ...]}` (from the port).
- `GET /cameras/{name}/latest.jpg` → the stored JPEG, `image/jpeg`; 404 if the
  camera is unknown or no frame captured yet.
- `/ws/panel` already multiplexes `{"type":...}`; add the `camera` push beside
  `weather`/`documents`. Auth as every route: bearer/device session.

**Config** — `config.py`: `BYTE_CAMERAS` as JSON, a list of
`{name, host, onvif_port=8899, user="", pass=""}`. Empty/unset → the segment
registers but `names()` is empty and the tool reports no cameras. Added to
`.env.example` with an empty value.

**Registration** — `api/deps.py`: build the adapter from settings, register
`CameraSnapshot` under segment `cameras`, wire the frame store and the ws push.

## Tests

- `CameraPort` contract suite run against `FakeCameraPort` (and, marked
  `integration`, the real adapter): known name returns bytes + name; unknown →
  `UnknownCameraError`; forced outage → `CameraUnavailableError`.
- `CameraSnapshot` tool: success stores the frame, pushes once, returns the
  line; unknown and unavailable branches; `requires_confirmation is False`.
- Router: `GET /cameras` lists names; `latest.jpg` serves bytes / 404s;
  auth required.
- Config: `BYTE_CAMERAS` parsing, empty default.

## Left to the builder

- Exact ONVIF SOAP envelope reuse (the WS-UsernameToken helper already proven in
  `scratchpad/bin/onvif_stream.py` / `snapuri.py` — port it into the adapter,
  not a copy in tests).
- Whether the frame store lives as its own tiny port or a plain
  `lru_cache` object in `deps.py` — builder's call; in-memory either way.
- Snapshot URI re-resolve trigger (401/404 vs always) — builder's call.

## Related / parallel, not in this spec

- **Password remediation.** DVRIP (port 34567) returned `Ret=205` (account
  locked) during probing; a temporary lockout that clears itself and does not
  affect RTSP/ONVIF/snapshot or recording. The current admin password is
  unknown (ICSee likely set one at install). Changing it over 34567 needs the
  current password from the owner; tracked in `[[project-home-cameras]]`, not
  blocking this feature.
