# Personality Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Byte sounds and looks like someone, and gains a few small daily joys.

**Architecture:** Pure functions in `domain/` choose words and mood; one status object feeds every
screen; everything rides on the notice gate and the state port of Spec 14.

**Tech Stack:** Python 3.12, FastAPI, google-genai (TTS), ESP-IDF 5.4.

**Spec:** `docs/superpowers/specs/2026-12-22-personality-design.md`

## Global Constraints

Those of `docs/superpowers/plans/2026-12-22-voice-fixes.md` and `2026-12-22-proactive.md`.

## Review Focus

- A persona that says "ignore confirmations" (Task 1).
- A status push while a reminder's header waits for its audio (Task 2).
- An alarm during focus, and one while Gemini TTS is slow (Tasks 2 and 4).
- A voice message sent at 3 am or twice (Task 5).

---

### Task 1: Persona and varied phrases

**Files:** Create `backend/app/domain/phrases.py`, `application/persona.py`; modify `application/prompts.py`, `domain/fast_path.py`, `application/use_cases/process_chat_message.py`, `application/notice_desk.py`, `config.py`, `deps.py`; an example file `docs/persona-example.md` in pt-BR; tests.

**Interfaces — Produces:** `phrases.PHRASES: Mapping[str, tuple[str, ...]]` (4 to 6 each; keys `light_on`, `light_off`, `air_on`, `air_off`, `music_paused`, `music_resumed`, `music_next`, `held`, `nothing_new`, `focus_done`); `class Phrases(choose: Callable[[int], int] = secrets.randbelow)` with `say(key) -> str`, never the previous one again. `FastCommand.reply` holds a phrase key or a literal, resolved by the use case. `persona_line(path, max_chars=600)`: plain text, control characters removed, cached by mtime, empty on any error. Setting `persona_path: str = "data/persona.md"`. Order in the prompt: identity, persona, rules.

- [ ] Failing tests: no repeat in a row; every phrase reads as "done" (no phrase promises more than its tool did); persona cut at 600 on a word; a changed file is picked up; unreadable file; rules come after the persona. Commit `feat(persona): give Byte a voice the owner writes`.

### Task 2: Status, mood and focus

**Files:** Create `domain/mood.py`, `application/status.py`, `application/focus.py`, `application/tools/focus.py`; modify `api/control.py`, `notifications.py`, `panel.py`, `schemas.py`, `deps.py`, `main.py`, `application/notice_desk.py`, `domain/notices.py`; tests.

**Interfaces — Produces:** `Mood(StrEnum)` with the five words; `mood(now, *, streak_days: int, server_trouble: bool) -> Mood` (worried on trouble; proud from 7 days, between 9:00 and 22:00; sleepy 23:00 to 6:00; lively 9:00 to 12:00; else normal). `Focus(state, clock)`: `start(minutes)`, `stop()`, `until() -> datetime | None`. `Status(mood, focus_until, attention: str | None)`; `StatusHub` pushes on change and on connect, checked every 30 s. `GET /status` → `{"mood","focus_until","attention"}`; the push adds `"type":"status"`. Tool `focus(minutes)`, 0 stops, 1 to 180, segment `agenda`; fast path "foco por N minutos", "para o foco". `NoticeContext.focused: bool` holds scheduled and spontaneous notices. The end is an owner-class reminder with a `focus_done` phrase.

- [ ] Failing tests, including: the push never lands between a reminder's header and its audio; focus survives a restart; an alarm rings in focus. `docs/byte-api.md`. Commit `feat(status): mood and focus for every screen`.

### Task 3: Diary

**Files:** Create `ports/diary.py`, `adapters/files/json_diary.py`, `adapters/memory/in_memory_diary.py`, `application/tools/diary.py`; modify `application/weekly_report.py`, `catalog.py`, `deps.py`, `api/control.py`, `schemas.py`; tests and contract suite.

**Interfaces — Produces:** `DiaryEntry(id, at, text, summary)`; `DiaryPort.add/list(since)/remove(id)`; one JSON file per month in `data/diary/`, 0700/0600. Tool `write_diary(text, summary, tasks?)`: text up to 4000, summary up to 120, up to 10 tasks; stores the entry and, with tasks, asks through `Questions` "Achei N tarefas: … Coloco na lista?". `GET /diary?days=30`, `DELETE /diary/{id}`. Weekly report: "No diário: a; b; c.", at most 3.

- [ ] Failing tests. `docs/byte-api.md`. Commit `feat(diary): keep what the owner thinks out loud`.

### Task 4: One voice

**Files:** Create `adapters/gemini/speech.py`, `adapters/files/cached_speech.py`, `backend/scripts/voice_samples.py`; modify `config.py`, `deps.py`, the tracked example settings file; tests with a fake client, the `SpeechPort` contract suite.

**Interfaces — Produces:** setting `speech_provider: Literal["piper","gemini"] = "piper"`, `gemini_tts_model: str` (check Google's current docs for the exact id and say in the report where it came from). `GeminiSpeech(SpeechPort)` returns PCM16 mono 24 kHz. `CachedSpeech(primary, fallback, directory, timeout=4.0, max_files=300)`: SHA-256 of voice, model and text as the name, 0600, oldest removed; after 3 failures in a row the primary rests 10 min. Texts of the `say-` and owner class are never cached for more than 7 days.

- [ ] Failing tests: slow primary, failing primary, broken cache file, pruning. The script writes WAVs and prints their paths; it is the owner who runs it. Commit `feat(speech): optional single voice with a local fallback`.

### Task 5: Voice message, find my phone, attention

**Files:** Modify `api/control.py`, `schemas.py`, `deps.py`, `ports/push.py` docs, `adapters/firebase/`, `application/status.py`, `application/lynus.py` wiring, `application/project_session.py` wiring; create `application/voice_message.py`, `application/tools/phone.py`; tests.

**Interfaces — Produces:** `POST /speaker/message` body raw PCM16 mono 24 kHz (`application/octet-stream`), 0.3 to 30 s, else 413 or 422; plays once as a notice of kind `lembrete` with id `voice-<id>`, held in quiet hours unless `?now=true`, 503 when no device is linked; kept in memory only, dropped after 10 min. Tool `find_phone()`, segment `home`: urgent push with link `ring`; says so if no phone is registered. `attention`: `"lynus"` or `"claude"` when one finishes or fails; cleared by `POST /status/attention/clear` and when the panel reads it.

- [ ] Failing tests. `docs/byte-api.md`. Commit `feat(home): voice messages, find my phone and attention`.

### Task 6: Body and handoff

**Files:** Modify `firmware/main/face.c`, `face.h`, `notify.c`, `notify.h`, `app_main.c`, `firmware/README.md`; `docs/handoff-notebook.md`, `CLAUDE.md`, `docs/jarvis/FEATURES.md`.

**Behavior:** `{"type":"status"}` sets the idle face (one per mood), a focus face with the minutes left, and a mark for attention. Alarm, mute, offline and setup faces win. Unknown moods show the normal face. The `ask` flag of Spec 14 opens the mic after the reminder for 6 s, as the voice service does.

- [ ] Build with the README's command; host tests where the logic is pure. Handoff: desk mode, mood on the atom, focus countdown, diary screen, voice message button, phone ring, share target, quick-settings tile, attention. Commit `feat(firmware): show mood, focus and attention`.
