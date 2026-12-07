# Camera Snapshot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Byte captures one still JPEG from a named home camera and shows it to the owner via the panel, without the model ever seeing the image.

**Architecture:** Hexagonal. `CameraPort` is the capture seam; an ONVIF adapter resolves the camera's snapshot URI and fetches the JPEG over plain HTTP. A `CameraHub` (application) holds the latest frame per camera, notifies listeners, and is driven by the `camera_snapshot` tool; the panel reads frames over new GET routes and is nudged by a `{"type":"camera"}` push on `/ws/panel`.

**Tech Stack:** Python 3.12, FastAPI, aiohttp, pydantic-settings, pytest. No ffmpeg, no new container.

**Spec:** `docs/superpowers/specs/2026-12-07-camera-snapshot-design.md`

## Global Constraints

- `domain/` is Pydantic-free: `@dataclass(frozen=True, slots=True)`. Pydantic only in `api/` and `config.py`.
- Every port is `ABC` + `@abstractmethod`. Async for all I/O ports; domain sync.
- `pyright --strict` passes, no bare `Any`. `ruff check . && ruff format .`. Coverage ≥ 80% (only `adapters/openai/**` and pure `ports/` omitted; the new ONVIF adapter is **not** omitted — its contract suite runs against the fake).
- No `print()` / naked `logging`; `LoggerPort` only. **Never log the snapshot URL, credentials, or image bytes** — log camera name, duration, status.
- Errors inherit `app.domain.exceptions.DomainError`; adapters wrap vendor/HTTP errors before crossing the port and keep `__cause__`.
- Singletons only via `lru_cache` in `api/deps.py`. Time via the injected `Callable[[], datetime]` from `get_wall_clock()`.
- The model passes a configured **name**, never an IP or id. Unknown name fails loudly.
- One unavailable camera must never stall or error boot, chat, the panel or another tool. Every camera HTTP call has a short bounded timeout (~5 s).
- Tool copy and the model-facing description are pt-BR; code/comments English.

## Review Focus

- **Unknown or path-like camera name in `GET /cameras/{name}/latest.jpg`** → 404, never a crash or file access. (Task 7)
- **Camera returns HTTP 200 with a non-JPEG body** (XM returns a text/HTML error page with 200 on some faults) → `CameraUnavailableError`, frame not stored. (Task 3)
- **Snapshot URL hangs / slow camera** → bounded timeout → `CameraUnavailableError`, not an indefinite await. (Task 3)
- **`latest.jpg` requested before any snapshot was taken** → 404 with a clear body, not a 500. (Task 7)
- **A broken panel link raising inside `changed()`** must not fail the tool that captured the frame. (Task 5)

---

### Task 1: Domain frame + errors

**Files:**
- Create: `backend/app/domain/camera.py`
- Modify: `backend/app/domain/exceptions.py`
- Test: `backend/tests/unit/domain/test_camera.py`

**Interfaces:**
- Produces: `CameraFrame(camera: str, jpeg: bytes, taken_at: datetime)` frozen slots dataclass; `UnknownCameraError(DomainError)`, `CameraUnavailableError(DomainError)`.

- [ ] **Step 1: Write the failing test**
```python
def test_frame_is_frozen_and_carries_fields():
    f = CameraFrame(camera="garagem", jpeg=b"\xff\xd8\xff", taken_at=datetime(2026, 12, 7, tzinfo=UTC))
    assert f.camera == "garagem" and f.jpeg.startswith(b"\xff\xd8")
    with pytest.raises(FrozenInstanceError):
        f.camera = "x"  # type: ignore[misc]

def test_errors_are_domain_errors():
    assert issubclass(UnknownCameraError, DomainError)
    assert issubclass(CameraUnavailableError, DomainError)
```
- [ ] **Step 2: Run to verify it fails** — `pytest backend/tests/unit/domain/test_camera.py -v` → FAIL (import error).
- [ ] **Step 3: Implement** `CameraFrame` in `domain/camera.py` (`@dataclass(frozen=True, slots=True)`); add `UnknownCameraError` and `CameraUnavailableError` to `domain/exceptions.py` beside the existing `*Unavailable*`/`Unknown*` errors.
- [ ] **Step 4: Run to verify it passes** — same command → PASS.
- [ ] **Step 5: Commit** — `feat(camera): add CameraFrame domain type and errors`.

---

### Task 2: CameraPort + fake + contract suite

**Files:**
- Create: `backend/app/ports/camera.py`
- Create: `backend/tests/fakes/camera.py`
- Create: `backend/tests/contracts/test_camera_port.py`

**Interfaces:**
- Consumes: Task 1 types.
- Produces: `CameraPort` ABC with `async def snapshot(self, name: str) -> CameraFrame` and `def names(self) -> tuple[str, ...]`. `FakeCameraPort(frames: Mapping[str, bytes], *, down: set[str] = set(), clock)` — returns a `CameraFrame` for a known name, raises `CameraUnavailableError` for a name in `down`, `UnknownCameraError` otherwise; `names()` returns the configured keys.

- [ ] **Step 1: Write the failing contract test** — parametrized over a factory fixture (returns a `CameraPort` seeded with name `"garagem"`, bytes `b"\xff\xd8\xff..."`, and `"quintal"` forced down):
```python
async def test_snapshot_returns_jpeg_for_known_camera(camera):
    f = await camera.snapshot("garagem")
    assert f.camera == "garagem" and f.jpeg.startswith(b"\xff\xd8")

async def test_unknown_camera_raises(camera):
    with pytest.raises(UnknownCameraError):
        await camera.snapshot("inexistente")

async def test_unavailable_camera_raises(camera):
    with pytest.raises(CameraUnavailableError):
        await camera.snapshot("quintal")

def test_names_lists_configured(camera):
    assert "garagem" in camera.names()
```
- [ ] **Step 2: Run to verify it fails** — `pytest backend/tests/contracts/test_camera_port.py -v` → FAIL.
- [ ] **Step 3: Implement** `CameraPort` (ABC) and `FakeCameraPort`. The contract module exposes a `camera` fixture bound to `FakeCameraPort`; Task 3 re-parametrizes the same suite for the real adapter.
- [ ] **Step 4: Run to verify it passes** → PASS.
- [ ] **Step 5: Commit** — `feat(camera): add CameraPort, fake, contract suite`.

---

### Task 3: ONVIF snapshot adapter

**Files:**
- Create: `backend/app/adapters/onvif/__init__.py`
- Create: `backend/app/adapters/onvif/onvif_camera.py`
- Create: `backend/app/adapters/onvif/ws_security.py` (WS-UsernameToken digest header builder, ported from `scratchpad/bin/snapuri.py`)
- Test: `backend/tests/unit/adapters/test_onvif_camera.py`
- Test (integration): `backend/tests/integration/test_onvif_camera_real.py`

**Interfaces:**
- Consumes: Task 1 types, Task 2 `CameraPort`.
- Produces: `OnvifCamera(cameras: Sequence[CameraSettings], clock, logger, timeout: float = 5.0)` implementing `CameraPort`. `CameraSettings` is a `@dataclass(frozen=True, slots=True)` **defined in `adapters/onvif/onvif_camera.py`** (`name, host, onvif_port, user, password`) so the adapter does not depend on the pydantic config model; `deps.py` (Task 7) maps `settings.camera_list()` onto it. `snapshot` resolves the ONVIF `GetSnapshotUri` once per camera (cached), then GETs the JPEG.

- [ ] **Step 1: Write the failing unit tests** using `aioresponses` (already a dev dep if present; otherwise a stubbed `aiohttp` session fixture) to mock the ONVIF POST and the JPEG GET:
```python
async def test_snapshot_fetches_jpeg_via_resolved_uri(adapter, mock_http):
    # ONVIF POST returns an envelope with <tt:Uri>http://cam/webcapture.jpg?...</tt:Uri>
    # the jpeg GET returns b"\xff\xd8\xff..." with content-type image/jpeg
    f = await adapter.snapshot("garagem")
    assert f.jpeg.startswith(b"\xff\xd8")

async def test_non_image_200_body_raises_unavailable(adapter, mock_http):
    # jpeg GET returns 200 text/html error page
    with pytest.raises(CameraUnavailableError):
        await adapter.snapshot("garagem")

async def test_timeout_raises_unavailable(adapter, mock_http):
    # jpeg GET raises asyncio.TimeoutError
    with pytest.raises(CameraUnavailableError):
        await adapter.snapshot("garagem")

async def test_unknown_name_raises(adapter):
    with pytest.raises(UnknownCameraError):
        await adapter.snapshot("nope")
```
- [ ] **Step 2: Run to verify it fails** → FAIL.
- [ ] **Step 3: Implement** `OnvifCamera`. Validity check for the JPEG: body starts with `b"\xff\xd8"` (JPEG SOI); anything else or a non-2xx or a timeout → `CameraUnavailableError` wrapping `__cause__`. Cache the resolved URI per name in a dict; on a GET that returns 401/404, drop the cache entry and re-resolve once. `names()` returns the configured names. Use one `aiohttp.ClientSession` per call with `aiohttp.ClientTimeout(total=self._timeout)`. Port the WS-UsernameToken builder into `ws_security.py` (SHA1 digest of nonce+created+password, base64), tested below.
- [ ] **Step 4: Add the WS-Security unit test** — `test_ws_security.py`: given a fixed nonce/created/password, the digest matches a precomputed base64 value.
- [ ] **Step 5: Re-run the port contract suite against the real adapter** — add an integration-marked parametrization binding the `camera` fixture to `OnvifCamera` pointed at `BYTE_CAMERAS` (skipped unless cameras are reachable). Run: `pytest backend/tests/unit/adapters/test_onvif_camera.py backend/tests/unit/adapters/test_ws_security.py -v` → PASS.
- [ ] **Step 6: Commit** — `feat(camera): add ONVIF snapshot adapter`.

---

### Task 4: Config — `BYTE_CAMERAS`

**Files:**
- Modify: `backend/app/config.py`
- Modify: `.env.example`
- Test: `backend/tests/unit/test_config.py` (add cases)

**Interfaces:**
- Produces: `CameraSettings(BaseModel)` with `name: str`, `host: str`, `onvif_port: int = 8899`, `user: str = ""`, `password: str = ""`; `Settings.cameras: list[CameraSettings] = []` parsed from JSON via a `mode="before"` validator (join the existing `_json_object` validator used for `tuya_lights`/`projects`); a `camera_list(self) -> tuple[CameraSettings, ...]` property.

- [ ] **Step 1: Write the failing test**
```python
def test_cameras_parse_from_json_env(monkeypatch):
    monkeypatch.setenv("BYTE_CAMERAS", '[{"name":"garagem","host":"192.168.0.47"}]')
    s = load_settings()
    assert s.camera_list()[0].name == "garagem"
    assert s.camera_list()[0].onvif_port == 8899

def test_cameras_default_empty(monkeypatch):
    monkeypatch.delenv("BYTE_CAMERAS", raising=False)
    assert load_settings().camera_list() == ()
```
- [ ] **Step 2: Run to verify it fails** → FAIL.
- [ ] **Step 3: Implement** the model, field, validator (extend the `@field_validator(..., mode="before")` list to include `"cameras"`), and property. Add `BYTE_CAMERAS=` (empty) with a one-line comment to `.env.example`.
- [ ] **Step 4: Run to verify it passes** → PASS.
- [ ] **Step 5: Commit** — `feat(camera): add BYTE_CAMERAS config`.

---

### Task 5: CameraHub + listener

**Files:**
- Create: `backend/app/application/camera_hub.py`
- Test: `backend/tests/unit/application/test_camera_hub.py`

**Interfaces:**
- Consumes: Task 1 types, Task 2 `CameraPort`.
- Produces:
  - `CameraListener(ABC)` with `async def changed(self, name: str) -> None` ("must not raise").
  - `CameraHub(camera: CameraPort)` with `async def snapshot(self, name: str) -> CameraFrame` (calls the port, stores the frame as that camera's latest, notifies every listener, returns the frame), `def latest(self, name: str) -> CameraFrame | None`, `def names(self) -> tuple[str, ...]` (delegates to the port), `attach(listener)`, `detach(listener)`.

- [ ] **Step 1: Write the failing tests**
```python
async def test_snapshot_stores_latest_and_notifies():
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=clock))
    seen: list[str] = []
    hub.attach(_Listener(seen.append))
    f = await hub.snapshot("garagem")
    assert hub.latest("garagem") is f and seen == ["garagem"]

async def test_latest_is_none_before_capture():
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=clock))
    assert hub.latest("garagem") is None

async def test_broken_listener_does_not_fail_snapshot():
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=clock))
    hub.attach(_Raising())  # changed() raises
    f = await hub.snapshot("garagem")  # must not raise
    assert hub.latest("garagem") is f

async def test_unavailable_propagates_and_stores_nothing():
    hub = CameraHub(FakeCameraPort({"quintal": b""}, down={"quintal"}, clock=clock))
    with pytest.raises(CameraUnavailableError):
        await hub.snapshot("quintal")
    assert hub.latest("quintal") is None
```
- [ ] **Step 2: Run to verify it fails** → FAIL.
- [ ] **Step 3: Implement** `CameraHub` and `CameraListener`. Notify inside `contextlib.suppress(Exception)` per listener (mirror `WeatherDisplay.show`). Store latest only after a successful capture.
- [ ] **Step 4: Run to verify it passes** → PASS.
- [ ] **Step 5: Commit** — `feat(camera): add CameraHub and listener`.

---

### Task 6: `camera_snapshot` tool

**Files:**
- Create: `backend/app/application/tools/cameras.py`
- Modify: `backend/app/application/tools/catalog.py`
- Test: `backend/tests/unit/application/tools/test_cameras.py`

**Interfaces:**
- Consumes: Task 5 `CameraHub`; `Tool`, `ToolSpec`, `object_schema`, `str_arg`.
- Produces: `CameraSnapshot(Tool)`, `spec.name = "camera_snapshot"`, `spec.segment = "cameras"`, one arg `camera` (string), `requires_confirmation` false. `catalog.build_tool_registry` registers it when a `CameraHub` is provided.

- [ ] **Step 1: Write the failing tests**
```python
async def test_snapshot_tool_reports_panel_line():
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=clock))
    tool = CameraSnapshot(hub)
    out = await tool.execute({"camera": "garagem"}, key="garagem")
    assert out == "Snapshot de garagem no painel."
    assert hub.latest("garagem") is not None

async def test_unknown_camera_lists_names():
    hub = CameraHub(FakeCameraPort({"garagem": b"\xff\xd8\xff"}, clock=clock))
    out = await CameraSnapshot(hub).execute({"camera": "x"}, key="x")
    assert "garagem" in out

async def test_unavailable_camera_message():
    hub = CameraHub(FakeCameraPort({"quintal": b""}, down={"quintal"}, clock=clock))
    out = await CameraSnapshot(hub).execute({"camera": "quintal"}, key="quintal")
    assert out == "Câmera quintal indisponível agora."

def test_not_confirmation_gated():
    assert CameraSnapshot.spec.requires_confirmation is False
```
- [ ] **Step 2: Run to verify it fails** → FAIL.
- [ ] **Step 3: Implement** `CameraSnapshot` (catch `UnknownCameraError` → `"Câmera desconhecida. Disponíveis: " + ", ".join(hub.names())`; `CameraUnavailableError` → the unavailable line). Register in `catalog.py` under segment `cameras` when the hub exists, following the `HealthExam`/`GetWeather` registration shape.
- [ ] **Step 4: Run to verify it passes** → PASS.
- [ ] **Step 5: Commit** — `feat(camera): add camera_snapshot tool`.

---

### Task 7: API routes + panel push + deps wiring

**Files:**
- Create: `backend/app/api/cameras.py`
- Modify: `backend/app/api/panel.py` (add `PanelCameraListener`, attach/detach)
- Modify: `backend/app/api/deps.py` (`get_camera_hub`, build `OnvifCamera` from settings, register the tool)
- Modify: `backend/app/api/app.py` (or wherever routers mount) to include the cameras router
- Modify: `backend/app/api/schemas.py` (`CamerasSchema`)
- Test: `backend/tests/unit/api/test_cameras_router.py`

**Interfaces:**
- Consumes: Task 5 `CameraHub`, Task 6 tool, Task 4 settings.
- Produces: `GET /cameras` → `CamerasSchema(cameras=list[str])`; `GET /cameras/{name}/latest.jpg` → `Response(media_type="image/jpeg")` or 404; `get_camera_hub() -> CameraHub | None` (None when no cameras configured — the segment still registers but lists nothing); `PanelCameraListener` sending `{"type":"camera"}`.

- [ ] **Step 1: Write the failing router tests** (FastAPI `TestClient`, auth header, a `get_camera_hub` override bound to a `CameraHub` over `FakeCameraPort`):
```python
def test_list_cameras(client):
    r = client.get("/api/v1/cameras", headers=AUTH)
    assert r.status_code == 200 and "garagem" in r.json()["cameras"]

def test_latest_404_before_capture(client):
    r = client.get("/api/v1/cameras/garagem/latest.jpg", headers=AUTH)
    assert r.status_code == 404

def test_latest_serves_jpeg_after_capture(client, hub):
    asyncio.run(hub.snapshot("garagem"))
    r = client.get("/api/v1/cameras/garagem/latest.jpg", headers=AUTH)
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/jpeg")

def test_latest_unknown_or_pathlike_name_404(client):
    assert client.get("/api/v1/cameras/..%2f..%2fetc/latest.jpg", headers=AUTH).status_code == 404

def test_requires_auth(client):
    assert client.get("/api/v1/cameras").status_code == 401
```
- [ ] **Step 2: Run to verify it fails** → FAIL.
- [ ] **Step 3: Implement** the router (unknown name or `hub.latest(name) is None` → 404; the name is a plain path param matched against `hub.names()`, never a filesystem path), `CamerasSchema`, `get_camera_hub` in `deps.py` (map `settings.camera_list()` onto the adapter's `CameraSettings`, build `OnvifCamera(...)`, wrap in `CameraHub`; return `None` if empty), wire the tool registration in the registry builder, mount the router, and add `PanelCameraListener` in `panel.py` attached when `get_camera_hub()` is not None.
- [ ] **Step 4: Run to verify it passes** → PASS.
- [ ] **Step 5: Full gate** — `cd backend && ruff check . && ruff format . && pyright && pytest`. Expected: green, coverage ≥ 80%.
- [ ] **Step 6: Commit** — `feat(camera): add /cameras routes and panel push`.

---

### Task 8: Docs — mark the feature and its backend contract

**Files:**
- Modify: `CLAUDE.md` (segments table: add `cameras`; API table: add the two routes and the `{"type":"camera"}` push; Current state: add Spec 10 row)
- Modify: `docs/web-api-contract.md` (the `/cameras` routes + push, for the PC panel session)

**Interfaces:** none (docs only). `CLAUDE.md` and `docs/` are shared-owned; editable from the server session.

- [ ] **Step 1:** Add the `cameras` segment row (tools talk to the home cameras via `CameraPort`), the API rows, and a Spec 10 Current-state row (`backend done; panel/app view pending (PC)`).
- [ ] **Step 2:** Document `GET /cameras`, `GET /cameras/{name}/latest.jpg`, and the `{"type":"camera","name"}` push in `docs/web-api-contract.md` so the PC session can build the view.
- [ ] **Step 3: Commit** — `docs(camera): document the cameras segment and routes`.

---

## Notes for the executor

- **Parallel, not in this plan:** the password remediation (DVRIP port 34567) is blocked on the owner supplying the current ICSee password and a temporary lockout clearing; tracked in the `[[project-home-cameras]]` memory and the spec. It does not gate any task here — the ONVIF snapshot path needs no valid password today.
- **Scratchpad references:** working WS-Security + snapshot-URI code is in `/tmp/claude-1000/s/670072641763/scratchpad/bin/snapuri.py`; port it into `adapters/onvif/ws_security.py`, do not import from scratchpad.
- The PC-owned panel/app view consumes Task 7's routes; `env_guard.py` will block editing `frontend/`/`app/` from this server session, as intended.
