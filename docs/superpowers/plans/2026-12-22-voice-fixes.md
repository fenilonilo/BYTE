# Voice Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fewer false conversations, no cut sentences, and the data and tools to retrain "Ei Byte".

**Architecture:** The voice service (`voice/`) gets a local speech gauge (Silero VAD) that drives the
session clocks and decides when audio may leave the house. The API learns two small things: activity
during long utterances, and telling the provider that audio paused. Host tools label clips, train the
owner filter and pack the training data.

**Tech Stack:** Python 3.12, asyncio, numpy, onnxruntime/openWakeWord 0.6.0, FastAPI, google-genai, ESP-IDF 5.4 (C).

**Spec:** `docs/superpowers/specs/2026-12-22-voice-fixes-design.md`

## Global Constraints

- Work only in the worktree. Never touch `frontend/`, `app/`, `voice/training/`, `voice/models/`.
- Never read or print `.env` or a container's environment. No vendor calls in tests.
- No `docker compose`, `systemctl`, `git push`, `git merge`, `tailscale serve`.
- `CLAUDE.md` hard rules: ports are ABCs, no `print()` in app code (a CLI tool may write to stdout with `sys.stdout.write`), pyright strict, line length 100, comments only for a non-obvious why.
- Code, comments and docs in English; anything the owner reads or hears in pt-BR.
- Logs carry ids, counts and durations only: never transcripts, tool arguments or audio.
- New messages are additive: old client with new API and new client with old API keep working.
- A change a client can see updates `docs/byte-api.md` (body + Changelog) in the same commit.
- Conventional Commits, English, ending with `Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>`.

## Review Focus

- The owner pauses 2–3 s mid-sentence: the session must stay open and keep streaming (Task 1).
- The TV talks for ten minutes after a false wake: the session must end (Tasks 1 and 3).
- The VAD model fails to load: the service must still start and answer (Task 1).
- The disk is full or read-only: a wake must still open a session (Task 4).
- The filter is on but was never trained: Byte must still answer, and say so (Task 6).

---

### Task 1: Speech gauge and session clocks

**Files:** Create `voice/voice/speech.py`; modify `voice/voice/session.py`, `voice/voice/config.py`, `voice/voice/main.py`, `voice/tests/fakes/voice.py`; test `voice/tests/unit/test_session.py`, `test_config.py`.

**Interfaces — Produces:**
- `voice/session.py`: `class SpeechGauge(Protocol)`: `__call__(self, frame: bytes) -> float`, `reset(self) -> None`.
- `VoiceSession(..., speech: SpeechGauge | None = None)`. `None` means no gauge: every frame is sent as today and speech never extends a clock.
- `SessionConfig`: remove `speech_rms`; add `speech_threshold: float = 0.5`, `speech_frames: int = 3`, `max_talk_seconds: float = 90.0`.
- `voice/speech.py`: `class SileroGauge` (wraps `openwakeword.vad.VAD`, its own instance, `predict(x, 640)`; `reset()` calls `reset_states()`), and `def load_gauge(log: LoggerPort) -> SpeechGauge | None` which logs `voice.vad_unavailable` with the error type and returns `None` on any failure.
- `VoiceSettings`: remove `speech_rms`; add `speech_threshold` (default 0.5, `gt=0, lt=1`). `voice.ready` logs it in place of `speech_rms`.

**Behavior:**
- "Speech now" = the last `speech_frames` gauge scores in a row were `>= speech_threshold`.
- `heard_speech` becomes true on speech now (or a user transcript), no longer from RMS. `peak_rms` stays in `voice.session_end`.
- In live, unmuted: speech now sets `_last_activity = now`, but only until `max_talk_seconds` after the first speech since the last server message. Any server message clears that start.
- The gauge resets at the wake and when the mic unmutes after playback. It does not run while muted.
- `no_speech_seconds` keeps its meaning and now works, because room noise is not speech.
- While speech is on in live, send `{"type":"speaking"}` at most once every 2 s.

- [ ] Write failing tests (fake gauge: `FakeGauge(scores: list[float], default: float = 0.0)`, counts `resets`):
  - `test_talking_past_the_idle_time_keeps_the_session_open`: turn_done, 12 s of speech frames, session still live; then 8.1 s of silence closes with `idle_close`.
  - `test_a_pause_shorter_than_the_idle_time_keeps_streaming`: 4 s speech, 3 s silence, 4 s speech; every frame was sent.
  - `test_room_noise_closes_an_unanswered_wake`: loud frames (RMS 900), gauge 0.1, closes with `no_speech` after 6 s.
  - `test_two_speech_frames_are_a_click_not_speech`: `heard_speech` stays false.
  - `test_endless_speech_without_an_answer_stops_extending`: speech for 90 s + 8.1 s after turn_done closes the session.
  - `test_a_server_message_restarts_the_talk_limit`.
  - `test_speaking_is_reported_at_most_every_two_seconds`: 5 s of speech → 3 messages.
  - `test_without_a_gauge_everything_works_as_before`.
- [ ] Implement; delete RMS-threshold code and its tests that no longer apply.
- [ ] `voice` suite, ruff, pyright green. Update `docs/VOICE.md` (settings, the "known limitation" paragraph) and `.env.example` if it names the old setting.
- [ ] Commit `fix(voice): let local speech detection run the session clocks`.

### Task 2: Hold audio until someone speaks, keep the echo tail, minimum peak

**Files:** Modify `voice/voice/session.py`, `config.py`, `main.py`; create `voice/voice/replay.py`; test `voice/tests/unit/test_session.py`, `voice/tests/unit/test_replay.py`.

**Interfaces — Consumes:** Task 1's gauge and `SessionConfig`. **Produces:** `SessionConfig.min_peak: float = 0.0`; `VoiceSettings.min_peak` default `0.87` (`ge=0, lt=1`), logged in `voice.ready`; `replay(directory: Path, labels: Mapping[str, str], detector_factory: Callable[[], Detector], config: SessionConfig) -> ReplayResult` with `ReplayResult(kept_owner: int, total_owner: int, kept_false: int, total_false: int)`; labels are `"eu"`, `"nao"`, `"descartar"`.

**Behavior:**
- Connecting: no frame is dropped because of the chime. Frames are held. Until the first speech only the last `speech_frames + 2` frames are kept; after it, all of them, up to `buffer_seconds`.
- Live before the first speech: keep holding; send nothing. At the first speech, send the held frames in order, then stream every frame for the rest of the session.
- Without a gauge the first frame counts as the first speech (today's behavior, chime mute included).
- Echo tail: frames in the 0.3 s after playback are held and scored. After the tail hold two more frames. Both speech → send tail + both. Otherwise → drop the tail, send the two.
- Opening a conversation needs `patience` hits **and** a peak `>= min_peak`. With enough hits but a low peak, keep counting frames until the score falls below the threshold; then log `voice.wake_rejected` as today. Ringing alarms and barge-in ignore `min_peak`.

- [ ] Failing tests: `test_speech_over_the_chime_reaches_the_model`, `test_silence_after_a_wake_sends_nothing`, `test_audio_before_the_first_speech_is_trimmed` (exactly `speech_frames + 2` frames lead), `test_held_frames_keep_their_order_across_ready`, `test_owner_talking_through_the_echo_tail_is_sent`, `test_byte_echo_alone_is_dropped`, `test_low_peak_does_not_open_a_conversation`, `test_a_peak_reached_after_patience_opens`, `test_low_peak_still_stops_an_alarm`, `test_low_peak_still_cuts_byte_off`.
- [ ] `voice/replay.py`: reads the WAVs named in the labels, feeds each clip to a fresh `VoiceSession` in 1280-sample frames with a fake link, counts those that leave `idle`. CLI: `python -m voice.replay <dir> <labels.json> [--model PATH] [--min-peak X]`, one summary line in pt-BR. Test with synthetic WAVs and a fake detector.
- [ ] Voice suite, ruff, pyright. Docs: `docs/VOICE.md`. Commit `fix(voice): send audio only once someone speaks and ask for a clear wake`.

### Task 3: Server activity and audio pause

**Files:** Modify `backend/app/domain/live.py`, `backend/app/ports/live_session.py`, `backend/app/adapters/gemini/live_events.py`, `live_session.py`, `backend/app/adapters/openai/live_session.py`, `backend/app/application/use_cases/run_live_session.py`, `backend/tests/fakes/live.py`; tests beside the existing ones.

**Interfaces — Produces:**
- `domain/live.py`: `UserActivity` (frozen, slots, no fields), added to `LiveEvent`.
- `LiveSession.pause_audio(self) -> None` (async, abstract): "The client stopped sending audio for now. Sending again resumes." Gemini: `send_realtime_input(audio_stream_end=True)` inside `_provider_errors()`; OpenAI: no-op with a one-line docstring saying why.
- `LiveLimits`: `pause_seconds: float = 1.0`, `max_user_turn_seconds: float = 120.0`.

**Behavior:**
- The Gemini mapper emits `UserActivity()` for every non-empty input transcription piece, besides what it emits today.
- `LiveRun` treats `UserActivity` and a client `{"type":"speaking"}` the same: `_touch()`, unless more than `max_user_turn_seconds` passed since the first of them after the last assistant output or user transcript.
- One `pause_audio()` per pause: when no client audio frame arrived for `pause_seconds` and at least one arrived since the last `pause_audio()`. It must not fire before the first frame. A `pause_audio` failure ends the run the way `send_audio` failures do.

- [ ] Failing tests with the fake clock and scripted session: a 40 s utterance with pieces every 5 s survives a 30 s idle limit; `speaking` messages do the same; 121 s of pieces with no answer ends as idle; one pause → one call; a second pause after new audio → a second call; no audio → no call; continuous audio → no call; mapper emits `UserActivity` for the second and later pieces; an unknown client message is still ignored.
- [ ] Backend suite, ruff, pyright. `docs/byte-api.md` and `docs/web-api-contract.md`: the optional `speaking` message. Commit `fix(live): count long speech as activity and tell the provider when audio pauses`.

### Task 4: Recordings of wakes, near misses and commands

**Files:** Modify `voice/voice/clips.py`, `session.py`, `main.py`; test `test_clips.py`, `test_session.py`.

**Interfaces — Produces:** `ClipStore.save(self, pcm: bytes, score: float, kind: ClipKind = "wake") -> str | None`, `ClipKind = Literal["wake", "near", "command"]`. Wakes stay in the store's root (the 113 existing clips keep their place); `near/` and `command/` are subfolders; `keep` applies per kind. The returned name includes the subfolder (`near/2026….wav`). `VoiceSession(save_clip: Callable[[bytes, float, ClipKind], str | None])`.

**Behavior:** folders `0700`, files `0600`, fixed at start for existing ones too. Near miss: on every `voice.wake_rejected`, the pre-roll, with the name added to the log line. Command: the frames of one user turn, from the first speech to the first assistant audio or the session's end, at most 30 s, score `0.0`; not saved when no speech was heard. All switched off together by `clip_seconds = 0`. A failed write never breaks a session.

- [ ] Failing tests for each sentence above, plus: a write error on `near/` leaves `wake` working; pruning one kind leaves the others alone.
- [ ] Voice suite, ruff, pyright. `docs/VOICE.md`: what is recorded, where, how to turn it off and delete it. Commit `feat(voice): keep near misses and commands for training`.

### Task 5: Labelling page and training pack

**Files:** Create `voice/voice/labels.py`, `voice/voice/review.py`, `voice/voice/review.html`, `voice/voice/pack.py`; tests `test_labels.py`, `test_review.py`, `test_pack.py`; modify `voice/pyproject.toml` only if the HTML needs packaging.

**Interfaces — Produces:** `labels.py`: `Label = Literal["eu", "nao", "descartar"]`; `class LabelStore(path: Path)` with `all() -> dict[str, Label]`, `set(name: str, label: Label | None) -> None` (atomic replace, 0600), file `labels.json` in the clip folder. `pack.build(clips: Path, labels: Mapping[str, Label], october: Path | None, out: Path) -> PackSummary`.

**Behavior:**
- `python -m voice.review [--port 8099] [--host-name NAME]`: stdlib `ThreadingHTTPServer` on `127.0.0.1` only. Pages: `/` (the HTML), `GET /api/clips` (wake and near clips, newest first, with label), `GET /clips/<name>` (WAV), `POST /api/label`. Names must match a listed clip (no path traversal). Refuse any `Host` other than `localhost`, `127.0.0.1` or `--host-name`; `POST` needs `Content-Type: application/json` and the header `X-Byte: 1`. Commands are not listed: they need no label.
- The page is in pt-BR, works on a phone, one clip at a time, keys `1/2/3` and space, shows how many are left, undo. No external assets. CSP `default-src 'self' 'unsafe-inline'`.
- The pack: `positivos/` (the last 2.2 s of each "eu" clip + October's `real_positive`), `negativos/` (the last 4 s of each "nao" + `real_negative`), `sinteticos/positivos|negativos`, `teste/positivos|negativos` (every clip of the newest fifth of the labelled days, never in the training folders), `labels.json`, `LEIA-ME.md` in pt-BR with the notebook steps (Docker trainer, plan B, how to prove the new model with `voice.replay`, where the files go). Refuse to build with fewer than 20 "eu" or 10 "nao" labels, saying how many are missing.

- [ ] Failing tests for every rule above (server tested over a real loopback port with `http.client`).
- [ ] Voice suite, ruff, pyright. `docs/VOICE.md`: how to label and pack, including the exact `tailscale serve --bg --https=8445 http://127.0.0.1:8099` and `tailscale serve --https=8445 off`. Commit `feat(voice): label recordings and pack them for training`.

### Task 6: Owner filter

**Files:** Create `voice/voice/owner.py`, `backend/app/application/owner_filter.py`, `backend/app/application/tools/voice.py`; modify `voice/voice/wake.py`, `session.py`, `notifications.py`, `main.py`, `backend/app/api/notifications.py`, `control.py`, `schemas.py`, `deps.py`, `backend/app/application/tools/catalog.py`, `prompts.py`; tests beside each.

**Interfaces — Produces:**
- `WakeWord.features(self) -> NDArray[np.float32]`: the wake model's current input window, flattened.
- `owner.py`: `class OwnerModel` (weights, bias, mean, scale, threshold) with `score(features) -> float`, `save(path)`/`load(path) -> OwnerModel | None` as `.npz` with `allow_pickle=False`; `python -m voice.owner train` fits it from the labels (scikit-learn, imported inside the command), keeps the newest fifth of the days out, prints in pt-BR how many of each were right, picks the highest threshold that still accepts 97% of the owner's training clips, and saves `owner.npz` in the state folder.
- `class OwnerGate(model: OwnerModel | None, path: Path)`: `enabled: bool` (persisted, default False), `ready: bool`, `set(on: bool) -> bool` (False when asked to turn on without a model), `allows(features) -> bool` (True when off or not ready).
- `VoiceSession(..., is_owner: Callable[[], bool] = lambda: True)`: asked only when a conversation is about to open. A refusal logs `voice.not_owner`, saves the clip as `near`, resets the detector, plays nothing.
- Messages on `/ws/notifications`: server → client `{"type":"owner_only","on":bool}`; client → server, on link and after each change, `{"type":"owner_only","on":bool,"ready":bool}`.
- API: `GET /voice/owner-only` → `{"linked","on","ready"}`; `POST /voice/owner-only {"on": bool}` → the same action schema as `POST /speaker`, 409-style message handled as `POST /speaker` handles an unlinked client.
- Tool `set_owner_filter(on: bool)`, segment `home`, no confirmation: "Só o dono pode chamar o Byte por voz (true) ou qualquer pessoa (false)." Replies in pt-BR, including "ainda não treinei com a sua voz" and "o aparelho de voz está desligado". Fast path phrases: "so me escuta", "escuta todo mundo".

- [ ] Failing tests: gate off allows; on without a model allows and reports `ready: false`; on with a model blocks a low score; never consulted for alarms or barge-in; choice survives a restart; API unlinked, linked, not ready; tool texts; an old client that never reports leaves `ready` false.
- [ ] Both suites, ruff, pyright. `docs/byte-api.md`, `docs/VOICE.md`, `docs/jarvis/FEATURES.md`. Commit `feat(voice): optional owner-only wake`.

### Task 7: Firmware clocks

**Files:** Modify `firmware/main/dsp.c`, `dsp.h`, `live.c`, `firmware/tools/test_dsp.c`, `firmware/README.md`.

**Interfaces — Produces:** in `dsp.h`: `typedef struct { float floor; int run; } speech_t;` and `bool dsp_speech(speech_t *s, const int16_t *pcm, size_t n)`: true once 3 frames in a row have an RMS over `max(300, 2.5 * floor)`; the floor follows quiet frames down at once and rises at most 2% per frame that is not speech.

**Behavior:** the same as Tasks 1 and 2 where the board allows it: speech holds the 8 s clock (90 s cap); frames are held in `s_pre` while connecting and until the first speech, chime included; nothing is sent before it; `{"type":"speaking"}` at most every 2 s; the silent-start close stays at 12 s.

- [ ] Host tests in `tools/test_dsp.c`: steady noise of RMS 500 is not speech after it settles; speech at 4× the floor is; two loud frames are not; the floor recovers after a loud minute. Run: `cc -I main main/dsp.c tools/test_dsp.c -lm -o /tmp/test_dsp && /tmp/test_dsp` (use the scratch folder, not `/tmp`).
- [ ] Build: the `docker run … idf.py build` from the README. Commit `fix(firmware): hold the conversation while the owner speaks`.

### Task 8: Handoff and closing docs

**Files:** Create `docs/handoff-notebook.md`; modify `CLAUDE.md` (Current state), `docs/VOICE.md`.

- [ ] Handoff in pt-BR for the Claude Code session on the notebook: the wake rule for the panel (`WAKE_THRESHOLD` 0.5 per frame, 3 frames, peak 0.87; files `frontend/wake.js`, `frontend/live.js`), the owner filter switch (panel Ajustes and app), the training steps, and the contracts it needs. Later stages append to it.
- [ ] Commit `docs(voice): hand the notebook its share of the voice work`.
