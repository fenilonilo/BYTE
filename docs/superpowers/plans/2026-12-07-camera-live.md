# Camera live view + PTZ — Implementation Plan (server side)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Byte opens a live WebRTC view of a named home camera on request (relaying SDP to a
go2rtc sidecar), moves it (ONVIF PTZ), and tells the panel through `/ws/panel`.

**Architecture:** go2rtc pulls RTSP and serves WebRTC on port 8555; its API is reachable only
from `api`. Byte registers each camera's stream in go2rtc at runtime (credentials stay in
`BYTE_CAMERAS`), relays the viewer's SDP offer, keeps a one-camera "live" state that tools and
routes change, and drives PTZ through the existing ONVIF adapter. Panel (`frontend/`) and app
(`app/`) viewers are PC work, out of this plan.

**Tech Stack:** Python 3.12, FastAPI, aiohttp, ONVIF SOAP (hand-written, like Spec 10),
go2rtc (Docker), pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-camera-live-design.md`

## Global Constraints

- Hexagonal rules of `CLAUDE.md`: ports `ABC` + `@abstractmethod`; domain dataclasses
  `frozen=True, slots=True`; vendor HTTP only inside `adapters/onvif/` and `adapters/go2rtc/`;
  vendor errors wrapped in a `DomainError` subclass with `__cause__`.
- `ruff check .`, `pyright` (strict), `pytest` (coverage ≥ 80%) green after every task, run
  from `backend/`.
- Never log or return an RTSP URL, SDP, user or password. Log camera name, action, status, ms.
- Every go2rtc / camera call: aiohttp timeout 5 s, no retry loop.
- Speech strings in pt-BR, code/docs/commits in English, Conventional Commits.
- This session runs on the server: only `backend/`, `deploy/`, `docker-compose.yml`,
  `.env.example`, `docs/`, `CLAUDE.md` may change. Never read or print `.env`.
- go2rtc API (`:1984`) never published; port 8555 TCP+UDP published on all host interfaces
  (owner OK 2026-12-07).

## Review Focus

1. Camera names with spaces and accents (`Área do Fundo`) URL-encoded in every new route must
   resolve — test in Task 6.
2. go2rtc down or camera off while relaying an offer → `503` quickly, never `500` or a hang —
   tests in Tasks 3 and 6.
3. A lost "stop" (viewer drops mid-hold) must not leave the camera spinning → every
   `ContinuousMove` carries `<Timeout>PT1S</Timeout>` — test in Task 2.
4. Credentials never leak: the go2rtc adapter's logs and errors never contain the source URL —
   test in Task 3.
5. Opening a second camera replaces the first and pushes; closing with nothing open is a no-op
   — tests in Task 4.

---

### Task 1: Domain types and port contracts

**Files:**
- Modify: `backend/app/domain/camera.py`, `backend/app/domain/exceptions.py`,
  `backend/app/ports/camera.py`, `tests/fakes/camera.py`, `tests/contracts/test_camera_port.py`
- Create: `backend/app/ports/live_video.py`, `tests/fakes/live_video.py`,
  `tests/unit/domain/test_camera.py` (extend if present)

**Interfaces:**
- Produces:
  - `domain/camera.py`: `Quality = Literal["hd", "sd"]`;
    `@dataclass(frozen, slots) LiveView(camera: str, quality: Literal["auto","hd","sd"], opened_at: datetime)`;
    `DIRECTIONS: Mapping[str, tuple[float, float, float]]` and
    `ptz_vector(direction: str, speed: float = 0.5) -> tuple[float, float, float]`
    (raises `ValueError` for an unknown direction).
  - `domain/exceptions.py`: `LiveVideoUnavailableError(DomainError)`.
  - `CameraPort` adds `async move(name: str, pan: float, tilt: float, zoom: float) -> None`
    (all zero = stop) and `async stream_uri(name: str, quality: Quality) -> str`.
  - `ports/live_video.py`: `LiveVideoPort(ABC)` with
    `async answer(key: str, source: str, offer: str) -> str` and `async ping() -> None`
    (both raise `LiveVideoUnavailableError`).
  - `tests/fakes/camera.py`: `FakeCameraPort` records `moves: list[tuple[str, float, float, float]]`,
    `stream_uri` returns `f"rtsp://fake/{name}/{quality}"`; down/unknown behave like `snapshot`.
  - `tests/fakes/live_video.py`: `FakeLiveVideo(down: bool = False)` records
    `offers: list[tuple[str, str, str]]`, answers `"v=0 answer"`.

- [ ] **Step 1: Write failing tests**

```python
# tests/unit/domain/test_camera.py
@pytest.mark.parametrize(("word", "vec"), [
    ("esquerda", (-0.5, 0.0, 0.0)), ("direita", (0.5, 0.0, 0.0)),
    ("cima", (0.0, 0.5, 0.0)), ("baixo", (0.0, -0.5, 0.0)),
    ("zoom_in", (0.0, 0.0, 0.5)), ("zoom_out", (0.0, 0.0, -0.5)),
])
def test_ptz_vector(word: str, vec: tuple[float, float, float]) -> None:
    assert ptz_vector(word) == vec

def test_ptz_vector_unknown() -> None:
    with pytest.raises(ValueError):
        ptz_vector("girar")

# tests/contracts/test_camera_port.py (fake param only, like the existing suite)
async def test_move_unknown_raises(camera: CameraPort) -> None:
    with pytest.raises(UnknownCameraError):
        await camera.move("nope", 0.5, 0, 0)

async def test_stream_uri_unknown_raises(camera: CameraPort) -> None:
    with pytest.raises(UnknownCameraError):
        await camera.stream_uri("nope", "hd")
```

- [ ] **Step 2: Run** `pytest tests/unit/domain/test_camera.py tests/contracts/test_camera_port.py -v` — expect FAIL (import errors).
- [ ] **Step 3: Implement** the Interfaces above. `ptz_vector` multiplies the unit vector in `DIRECTIONS` by `speed`.
- [ ] **Step 4: Run** the same tests — PASS; then `pyright` (OnvifCamera now fails to instantiate — add `move`/`stream_uri` stubs raising `NotImplementedError` only until Task 2, or do Task 2 in the same branch before running the full suite).
- [ ] **Step 5: Commit** `feat(camera): add PTZ and live video port contracts`

### Task 2: ONVIF PTZ and stream URI

**Files:**
- Modify: `backend/app/adapters/onvif/onvif_camera.py`, `tests/unit/adapters/test_onvif_camera.py`

**Interfaces:**
- Consumes: `CameraPort.move`, `CameraPort.stream_uri`, `Quality` (Task 1).
- Produces: `OnvifCamera.move` and `OnvifCamera.stream_uri`.

Behavior:
- `move` with any non-zero value POSTs `ContinuousMove` (ver20 PTZ wsdl) to
  `http://{host}:{onvif_port}/onvif/ptz_service`, profile token `000`, `Velocity` with
  `PanTilt x=pan y=tilt` and `Zoom x=zoom`, and `<Timeout>PT1S</Timeout>`. All zero → `Stop`
  with `PanTilt` and `Zoom` `true`. Same WS-Security header as `GetSnapshotUri`.
- `stream_uri("hd")`: `GetStreamUri` on profile `000` (cached per camera), then rewritten to
  `rtsp://{quote(user)}:{quote(password)}@{host}:554/<path>` — the cameras answer RTSP 401
  unless digest credentials are sent (verified 2026-12-07). `stream_uri("sd")`: same URI with
  the path replaced by the module constant `SD_PATH = "user={u}&password={p}&channel=1&stream=1.sdp?real_stream"`
  (unverified; Task 7 confirms or corrects it).
- Network error / non-200 → `CameraUnavailableError` (with `__cause__`); log
  `camera.ptz` / `camera.stream_uri` with camera, status, ms. Never log the URI.

- [ ] **Step 1: Write failing tests** (reuse the file's `_Resp`/fake-session pattern):
  - `test_move_sends_continuous_move_with_timeout`: body contains `ContinuousMove`, `x="0.5"`, `PT1S`, posted to `.../onvif/ptz_service`.
  - `test_move_zero_sends_stop`: body contains `<Stop` and no `ContinuousMove`.
  - `test_move_network_error_wraps`: aiohttp `ClientError` → `CameraUnavailableError` with `__cause__`.
  - `test_stream_uri_hd_injects_credentials`: SOAP `<tt:Uri>rtsp://192.168.0.47:554/user=admin&amp;onvif=0.sdp?real_stream</tt:Uri>` → result starts with `rtsp://admin:@192.168.0.47:554/` and has no `&amp;`.
  - `test_stream_uri_never_logged`: after `stream_uri`, no log record value contains `rtsp://`.
- [ ] **Step 2: Run** `pytest tests/unit/adapters/test_onvif_camera.py -v` — FAIL.
- [ ] **Step 3: Implement** `move`, `stream_uri` and a shared `_soap(session, cam, service, body) -> str` helper (reuse it in `_resolve`).
- [ ] **Step 4: Run** — PASS; `pyright`, `ruff check .`.
- [ ] **Step 5: Commit** `feat(camera): add ONVIF PTZ and RTSP stream uri`

### Task 3: go2rtc adapter

**Files:**
- Create: `backend/app/adapters/go2rtc/__init__.py`, `backend/app/adapters/go2rtc/go2rtc_video.py`,
  `tests/unit/adapters/test_go2rtc_video.py`
- Modify: `tests/contracts/` — add `test_live_video_port.py` (fake + integration-marked real)

**Interfaces:**
- Consumes: `LiveVideoPort`, `LiveVideoUnavailableError` (Task 1).
- Produces: `Go2rtcVideo(base_url: str, logger: LoggerPort, timeout: float = 5.0)`.

Behavior:
- `answer`: `GET {base}/api/streams` (JSON object keyed by stream name); if `key` is absent,
  `PUT {base}/api/streams?name={key}&src={source}` (url-encode both). Then
  `POST {base}/api/webrtc?src={key}` with the raw SDP offer, `Content-Type: application/sdp`;
  the response body is the raw SDP answer. Non-2xx, network error or timeout →
  `LiveVideoUnavailableError(f"live video {key} unavailable")` with `__cause__`.
- `ping`: `GET {base}/api/streams`, 200 → ok.
- Logs `live.answer` with `stream=key`, status, ms. Never `source` or SDP.
- Verify the endpoint shapes against the pinned go2rtc version's README before coding.

- [ ] **Step 1: Write failing tests**: `test_answer_registers_missing_stream_then_relays`,
  `test_answer_skips_register_when_present`, `test_answer_timeout_raises_unavailable`
  (`TimeoutError` → `LiveVideoUnavailableError`), `test_answer_non_2xx_raises`,
  `test_logs_and_error_never_contain_source` (source `rtsp://admin:secret@h/x`; assert
  `"secret"` absent from every log value and from `str(exc)`), `test_ping_ok_and_down`.
- [ ] **Step 2: Run** `pytest tests/unit/adapters/test_go2rtc_video.py -v` — FAIL.
- [ ] **Step 3: Implement** `Go2rtcVideo`.
- [ ] **Step 4: Run** — PASS; `pyright`, `ruff check .`.
- [ ] **Step 5: Commit** `feat(camera): add go2rtc live video adapter`

### Task 4: CameraHub.move and CameraLive service

**Files:**
- Modify: `backend/app/application/camera_hub.py`, `tests/unit/application/test_camera_hub.py`
- Create: `backend/app/application/camera_live.py`, `tests/unit/application/test_camera_live.py`

**Interfaces:**
- Consumes: Task 1 types and fakes.
- Produces:
  - `CameraHub.move(name: str, pan: float, tilt: float, zoom: float) -> None` (pass-through).
  - `class LiveListener(ABC): async live_changed() -> None` (must not raise).
  - `class CameraLive(camera: CameraPort, video: LiveVideoPort, clock: Callable[[], datetime])`
    with `attach(listener)`, `detach(listener)`, `current() -> LiveView | None`,
    `async open(name: str, quality: Literal["auto","hd","sd"] = "auto") -> LiveView`,
    `async close() -> None`, `async answer(name: str, quality: Quality, offer: str) -> str`.
    Six public methods: the listener pair is the hub pattern — say so in the class docstring.
  - Stream key: `f"cam{index}_{quality}"`, `index` = position of `name` in `camera.names()`.

Behavior: `open` raises `UnknownCameraError` for a name not in `names()`, replaces any current
view, notifies listeners (exceptions suppressed, like `CameraHub`). `close` with nothing open
returns without notifying. `answer` checks the name, gets `camera.stream_uri(name, quality)`,
returns `video.answer(key, uri, offer)`.

- [ ] **Step 1: Write failing tests**: `test_open_sets_view_and_notifies`,
  `test_open_second_replaces_first` (current camera is the second, two notifications),
  `test_close_clears_and_notifies`, `test_close_when_empty_is_silent` (zero notifications),
  `test_open_unknown_raises`, `test_answer_uses_opaque_key_and_stream_uri`
  (`FakeLiveVideo.offers == [("cam1_sd", "rtsp://fake/Portão/sd", "v=0 offer")]` for names
  `("Área do Fundo", "Portão")`), `test_answer_video_down_raises`,
  `test_listener_error_is_swallowed`, and in `test_camera_hub.py` `test_move_passes_through`.
- [ ] **Step 2: Run** `pytest tests/unit/application/test_camera_live.py tests/unit/application/test_camera_hub.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(camera): add live view state and PTZ pass-through`

### Task 5: Tools

**Files:**
- Modify: `backend/app/application/tools/cameras.py`, `backend/app/application/tools/catalog.py`
- Test: `tests/unit/application/tools/test_cameras.py` (or the existing camera tool test file)

**Interfaces:**
- Consumes: `CameraLive`, `CameraHub.move`, `ptz_vector`.
- Produces (segment `cameras`, `requires_confirmation = False`):
  - `OpenCameraLive(live: CameraLive)` → `open_camera_live(camera, quality?)`; reply
    `"Abrindo {name} ao vivo."`.
  - `CloseCameraLive(live: CameraLive)` → `close_camera_live()`; reply `"Câmera fechada."`.
  - `MoveCamera(hub: CameraHub, sleep: Callable[[float], Awaitable[None]])` →
    `move_camera(camera, direction, amount?)`, `direction` enum
    `esquerda|direita|cima|baixo|zoom_in|zoom_out`, `amount` `pouco` (0.5 s, default) |
    `muito` (1.5 s): `move(*ptz_vector(direction))`, `await sleep(seconds)`, then
    `move(name, 0, 0, 0)` in a `finally`. Reply `"{name} movida para {direction}."`.
  - Unknown camera → `"Câmera desconhecida. Disponíveis: ..."`; `CameraUnavailableError` or
    `LiveVideoUnavailableError` → `"Câmera {name} indisponível agora."` (same as Spec 10).
  - `build_tools(..., camera_live: CameraLive | None = None, sleep=asyncio.sleep)` registers
    the open/close tools when `camera_live` is set and `MoveCamera` when `camera_hub` is set;
    docstring line added.

- [ ] **Step 1: Write failing tests**: open/close replies and state; `test_move_stops_after_amount`
  (fake sleep records `[1.5]`; `FakeCameraPort.moves == [("Portão", 0.5, 0, 0), ("Portão", 0, 0, 0)]`
  for `direita`/`muito`); `test_move_stops_even_if_sleep_cancelled`; unknown camera and
  unavailable replies; unknown direction → `ToolArgumentError` via `opt_enum`/`str_arg` path.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(camera): add live view and PTZ tools`

### Task 6: API, panel push, wiring, diagnostics

**Files:**
- Modify: `backend/app/api/cameras.py`, `backend/app/api/schemas.py`, `backend/app/api/panel.py`,
  `backend/app/api/deps.py`, `backend/app/config.py`, `backend/app/application/diagnostic_probes.py`
- Test: `tests/unit/api/test_cameras_router.py`, `tests/unit/api/test_deps.py`, `tests/unit/test_config.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - Setting `go2rtc_url: str | None = None` (`BYTE_GO2RTC_URL`).
  - `deps.get_camera_live() -> CameraLive | None` (`lru_cache`; `None` without cameras or
    `go2rtc_url`), built on the **same** `OnvifCamera` as `get_camera_hub` (extract
    `get_camera_port()` with `lru_cache`). Pass `camera_live=` into `build_tools`.
  - Schemas: `LiveViewSchema(camera: str, quality: str)`, `CameraLiveSchema(live: LiveViewSchema | None)`,
    `WebRtcOfferSchema(sdp: str (1..20000 chars), quality: Literal["hd","sd"] = "hd")`,
    `WebRtcAnswerSchema(sdp: str)`, `PtzSchema(pan, tilt, zoom: float, each ge=-1, le=1, default 0)`.
  - Routes (all under the existing token dependency):
    `GET /cameras/live`; `DELETE /cameras/live` (runs `close_camera_live` through
    `ToolRunner`, conversation `PANEL` from `api/control.py`; `204`);
    `POST /cameras/{name}/webrtc` → `CameraLive.answer`; `POST /cameras/{name}/move` →
    `CameraHub.move`; `POST /cameras/{name}/stop` → `move(name, 0, 0, 0)`;
    `POST /cameras/{name}/snapshot` → `camera_snapshot` through `ToolRunner`, `{message}`.
    Errors: unknown camera or feature off → `404`; `CameraUnavailableError` /
    `LiveVideoUnavailableError` → `503` with a generic body.
  - `/ws/panel`: `PanelLiveListener(LiveListener)` sends `{"type":"camera_live"}`; attached and
    detached like `PanelCameraListener`.
  - Diagnostics: `CheckSpec("cameras.live", "Câmeras ao vivo (go2rtc)", "Casa", "BYTE_GO2RTC_URL", probes.live_video(port) if configured else None)`; `probes.live_video` calls `ping()`.

- [ ] **Step 1: Write failing tests** in `test_cameras_router.py` with fakes:
  `test_live_state_roundtrip` (open via `CameraLive`, `GET` shows it, `DELETE` → `204`, `GET` → `{"live": null}`);
  `test_webrtc_returns_answer_for_accented_name` (path `/api/v1/cameras/%C3%81rea%20do%20Fundo/webrtc` → `200`, `{"sdp": "v=0 answer"}`);
  `test_webrtc_video_down_503`; `test_webrtc_unknown_404`; `test_webrtc_off_404` (no `CameraLive`);
  `test_move_and_stop` (`moves` recorded, `204`); `test_move_out_of_range_422` (`pan: 1.5`);
  `test_move_camera_down_503`; `test_snapshot_route_runs_tool`;
  `test_deps_live_none_without_go2rtc_url`; config test for `BYTE_GO2RTC_URL`.
- [ ] **Step 2: Run** `pytest tests/unit/api tests/unit/test_config.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** full `ruff check . && pyright && pytest` — all green, coverage ≥ 80%.
- [ ] **Step 5: Commit** `feat(camera): add live view, WebRTC relay and PTZ routes`

### Task 7: go2rtc deploy, docs, live check

**Files:**
- Create: `deploy/go2rtc.yaml`
- Modify: `docker-compose.yml`, `.env.example`, `docs/web-api-contract.md`, `CLAUDE.md`
  (cameras segment row, API table, current-state row), project memory `project-home-cameras.md`

Config decided:
- `docker-compose.yml` service `go2rtc`: image `alexxit/go2rtc:<latest 1.9.x, pinned>`,
  `./deploy/go2rtc.yaml:/config/go2rtc.yaml:ro`, ports `"8555:8555/tcp"` and `"8555:8555/udp"`
  only, env `WEBRTC_LAN=${BYTE_PUBLISH_HOST}` and `WEBRTC_TAILNET=${BYTE_TAILSCALE_IP}`,
  `restart: unless-stopped`. `api` gets `BYTE_GO2RTC_URL: http://go2rtc:1984` and **no**
  `depends_on` on go2rtc (resilience).
- `deploy/go2rtc.yaml`: `api: {listen: ":1984"}` plus `allow_paths` for `/api/streams` and
  `/api/webrtc` if the pinned version has it (otherwise a comment saying the Docker network is
  the only guard); `rtsp: {listen: ""}`; `webrtc: {listen: ":8555", candidates: ["${WEBRTC_LAN}:8555", "${WEBRTC_TAILNET}:8555"]}`;
  no `streams:`, no `exec`/`ffmpeg` modules.
- `.env.example`: `BYTE_TAILSCALE_IP=` with a comment (`tailscale ip -4`). The owner adds the
  real value to `.env` (`100.78.231.62`); this session never edits `.env`.

- [ ] **Step 1:** Write the compose service, `go2rtc.yaml`, `.env.example`; `docker compose config --quiet` (exit 0, prints nothing).
- [ ] **Step 2:** Ask the owner to add `BYTE_TAILSCALE_IP` to `.env`; then `docker compose up -d --build go2rtc api`; both `Up`, api `healthy`.
- [ ] **Step 3:** Inside `api`, confirm `curl`-style `GET http://go2rtc:1984/api/streams` → 200, and from the host `curl -m 3 http://127.0.0.1:1984/` fails (not published).
- [ ] **Step 4:** Relay a real offer for both cameras and qualities through `CameraLive.answer` inside the container (a throwaway `aiortc`-free check: post a minimal recvonly SDP and confirm an SDP answer with `m=video` and `H264`); then `GET /api/streams` shows a producer with codec + resolution for `cam*_sd`. If `sd` is not 704×576, find the right path and fix `SD_PATH` (Task 2) with its test.
- [ ] **Step 5:** With the owner's OK, one real move: `move_camera("Portão", "direita", "pouco")`; owner confirms it moved and stopped.
- [ ] **Step 6:** Docs: `web-api-contract.md` (new routes, `camera_live` push, URL-encoding note, viewer flow from the spec), `CLAUDE.md` rows; commit `docs(camera): document live view and PTZ` and `build(deploy): add go2rtc service`.
