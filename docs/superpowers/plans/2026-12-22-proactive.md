# Proactive Byte Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Byte speaks at the right moment, for a reason, without calling a model.

**Architecture:** One pure gate in front of `ReminderHub`; small state behind one new port; one loop
that runs independent triggers, each of which only puts a reminder in the store.

**Tech Stack:** Python 3.12, FastAPI, aiohttp, asyncio.

**Spec:** `docs/superpowers/specs/2026-12-22-proactive-design.md`

## Global Constraints

Those of `docs/superpowers/plans/2026-12-22-voice-fixes.md`, plus:

- New tools have a one-sentence pt-BR description: every live session pays for it in tokens.
- A tool returns text ready to be spoken, in pt-BR.
- Every loop, source and vendor call is bounded in time and guarded on its own; a failure logs the error type and silences only itself.
- All dates use the injected wall clock (`get_wall_clock`), never `datetime.now()`.
- A new tool goes in the `CLAUDE.md` segment table and in `docs/jarvis/FEATURES.md`.

## Review Focus

- Every integration down at once: alarms and the owner's reminders still ring (Task 1).
- A restart in the middle of a quiet day keeps it quiet (Task 1).
- The app never reported presence: nothing is sent to the phone by mistake (Task 2).
- Two questions at once: the answer goes to the right one (Task 3).
- Midnight, and quiet hours that cross it (Task 1).

---

### Task 1: State port, notice gate, quiet day

**Files:** Create `backend/app/ports/state.py`, `adapters/files/json_state.py`, `adapters/memory/in_memory_state.py`, `domain/notices.py`, `application/notice_desk.py`, `application/tools/notices.py`; modify `domain/reminders.py`, `application/reminder_hub.py`, `config.py`, `api/deps.py`, `application/tools/catalog.py`, `domain/fast_path.py`, the tracked example settings file; tests beside each, one contract suite for the port.

**Interfaces — Produces:**
- `class StatePort(ABC)`: `async read(self, key: str) -> dict[str, object]` (empty when absent), `async write(self, key: str, value: Mapping[str, object]) -> None`. Keys match `^[a-z_]{1,32}$`. `JsonState(directory: Path)`: one `<key>.json` per key, atomic replace, 0600, a corrupt file set aside as `JsonActionStore` does. Setting `state_dir: str = "data/state"`.
- `domain/reminders.py`: `AUTO_PREFIX = "auto-"`, `HELD_PREFIX = "held-"`, both not owned.
- `domain/notices.py`: `NoticeClass(StrEnum)` owner/scheduled/spontaneous; `notice_class(reminder) -> NoticeClass` (`held-` is scheduled); `Route(StrEnum)` deliver/hold/phone; `@dataclass NoticeContext(quiet: bool, talking: bool, away: bool, spontaneous_today: int)`; `route(reminder, ctx) -> Route`; `quiet_now(window: tuple[time, time] | None, now) -> bool` (start included, end excluded, may cross midnight); `MAX_SPONTANEOUS = 3`.
- `application/notice_desk.py`: `class NoticeDesk(state: StatePort, clock, window, *, talking: Callable[[], bool], away: Callable[[], Awaitable[bool]])`: `context() -> NoticeContext`, `quiet_today(on: bool)`, `delivered(reminder)` (counts spontaneous ones), `missed(reminder)` (last 20, text and time), `take_missed() -> tuple[Missed, ...]`, `mute(kind: str, days: int)`, `is_muted(kind) -> bool`, `last_kind: str | None`. Kind is the word after `auto-` in the id: `auto-<kind>-<rest>`.
- Tool `quiet(mode)`: `quieto` (until 05:00 of the next day), `normal`, `menos` (mutes the last spontaneous kind 30 days). Segment `agenda`. Fast path: "fica quieto hoje", "pode falar", "menos disso".

**Behavior:**
- Owner class always routes to deliver, even when the state store fails. Any failure in `context()` counts as deliver for all.
- A spontaneous notice over the daily limit is held; it expires into missed.
- `talking` is true while a live session is open. It must come from what already tracks it (see `LiveSlot`, `MusicDucker`), read through a small callable in `deps.py`, not an import from `api/` into `application/`.
- Two or more held notices released in the same tick are replaced by one `held-<timestamp>` reminder: "Enquanto você estava ocupado: A. B.", capped with `domain.briefing.cap`, expiring with the last of them. One alone goes out as it is. None of the originals is lost if the process dies in between: put the new one before removing the old ones.
- An expired reminder that is not of the owner class and was never delivered goes to missed before it is forgotten.

- [ ] Failing tests for every rule, the window over midnight, a restart that keeps the quiet day, a broken state store, and all existing `reminder_hub` tests unchanged.
- [ ] Commit `feat(notices): gate what Byte says on its own`.

### Task 2: Presence

**Files:** Create `application/presence.py`; modify `api/control.py`, `schemas.py`, `deps.py`; tests.

**Interfaces — Produces:** `class Presence(state, clock)`: `async report(state: Literal["home","away"]) -> bool` (True when it changed), `async away() -> bool` (False when unknown or older than 24 h), `on_change(callback: Callable[[bool], Awaitable[None]])` (argument: arrived). `POST /presence {"state": "home"|"away"}` → 204; `GET /presence` → `{"state": "home"|"away"|"unknown", "since": iso|null}`. Body with extra fields → 422, so a position can never be stored.

**Behavior:** `away()` feeds the desk. A callback that fails is logged and does not fail the request; callbacks run after the answer is sent.

- [ ] Failing tests: change detection, 24 h, restart, extra field refused, failing callback, away sends a scheduled notice straight to the phone and skips the speaker.
- [ ] `docs/byte-api.md`, `docs/web-api-contract.md`. Commit `feat(presence): let the phone say home or away`.

### Task 3: Questions with an answer

**Files:** Modify `domain/reminders.py`, `adapters/files/json_reminder_store.py`, `api/notifications.py`, `application/use_cases/run_live_session.py`, `process_chat_message.py`, `application/prompts.py`; create `application/questions.py`, `application/tools/questions.py`; voice: `voice/voice/notifications.py`, `session.py`, `main.py`; tests in both.

**Interfaces — Produces:**
- `Reminder.ask: bool = False` (old JSON files load). Message `{"type":"reminder","id","kind","ask":true}`; the key is absent when false.
- `application/questions.py`: `@dataclass Question(id: str, text: str, options: tuple[str, ...])`; `class Questions(state, clock)`: `register(kind: str, handler: Callable[[Mapping[str, object], str], Awaitable[str]])`; `ask(kind, question, data) -> None` (stored in state); `async pending() -> Question | None` (newest, asked less than 15 min ago); `async answer(option: str) -> str` (runs the handler, clears the question; unknown option raises `ToolArgumentError` naming the valid ones; nothing pending returns "não tenho pergunta em aberto").
- The 15 minutes start when the device acks or the phone receives it, not when it was created.
- Tool `answer_question(answer)`, segment `agenda`. `prompts.question_line(question) -> str`: `Você perguntou ao dono: "<text>". Se a fala dele responder a isso, chame answer_question com uma destas: <options>.` Added to the live and chat instructions only while pending.
- Voice: state `"asking"`. After an `ask` reminder finishes playing (and its echo tail), if the session is idle, listen up to 6 s with the gauge; no chime, nothing sent. Three speech frames open the link with the held audio. Silence returns to idle and logs `voice.question_unanswered`. The wake word works as always during it. Without a gauge the question is only spoken.

- [ ] Failing tests on both sides, including: an old voice service that ignores `ask`; two questions, the newer wins and the older is dropped; an answer after 15 minutes.
- [ ] `docs/byte-api.md`. Commit `feat(notices): ask a question and listen for the answer`.

### Task 4: Holidays

**Files:** Create `domain/holidays.py`, `ports/holidays.py`, `adapters/brasilapi/holidays.py`, `adapters/memory/in_memory_holidays.py`, `application/holiday_calendar.py`, `application/tools/holidays.py`; modify `application/scheduled_actions.py`, `block_alerts.py`, `briefing.py` wiring, `today.py`, `deps.py`; tests, contract suite for the port.

**Interfaces — Produces:** `Holiday(day: date, name: str)`; `HolidayPort.national(year: int) -> tuple[Holiday, ...]` (`GET https://brasilapi.com.br/api/feriados/v1/{year}`, items `date`, `name`, `type`; 5 s; `HolidayError(DomainError)`). `class HolidayCalendar(port, state, clock)`: `on(day) -> Holiday | None`, `next(within_days: int) -> Holiday | None`, `teach(day, name, yearly: bool)`, `forget(name) -> bool`, `skip(day)`, `skipped(day) -> bool`. National ones cached in state per year; a failed fetch uses the cache and retries after 1 h; it never raises. Tool `holidays(action, date?, name?, yearly?)` with `listar`, `ensinar`, `esquecer`.

**Behavior:** a WEEKDAYS action due on a skipped day is rescheduled without running, logged `actions.skipped_holiday`. Block alerts do not fire on a holiday. Briefing: "Hoje é feriado: X." or, within 7 days, "Próximo feriado: X, sexta-feira, 25 de dezembro.". Today gains an item of kind `holiday`.

- [ ] Failing tests, including the offline first run and 29 February for a yearly one. Commit `feat(holidays): know the holidays and respect them`.

### Task 5: Triggers

**Files:** Create `application/proactive.py`, `application/triggers.py`; modify `domain/weather.py`, `adapters/openmeteo/`, `adapters/memory/in_memory_weather.py`, `main.py`, `deps.py`; tests.

**Interfaces — Produces:** `class Trigger(ABC)`: `kind: str`; `async check(now) -> Reminder | None`. `run_proactive(triggers, store, desk, log, *, sleep)`: every 60 s, each trigger guarded, 8 s each, muted kinds skipped, an id fired once is not fired again (kept in state for 7 days). `HourlyPoint.uv: float = 0.0` from Open-Meteo's `uv_index`. Classes `BlockDone`, `RunWeather`, `BillDue`, `HolidayEve` (question from Task 4, 20:00 to 21:30), and `presence_changed(arrived: bool)` for the air conditioner and the scene "chegada".

**Behavior:** exactly the spec's table. `BlockDone` looks at tasks with a start, a duration and "estud" or "go" as a whole word in kind or title; options `sim` → Feita, `minima` → Mínima, `nao` → left as it is. Its question names the task. Every reminder expires (2 h, the run weather at the run's start). The scene and the air check use `ToolRunner` / `ClimatePort` as `BlockAlerts` does.

- [ ] One failing fake-clock test per trigger: fires, does not fire a minute early, not twice, not when its source raises, not when muted. Commit `feat(proactive): speak up for study, weather, bills and the empty house`.

### Task 6: Habits

**Files:** Create `domain/habits.py`, `application/habits.py`; modify `application/tool_runner.py`, `deps.py`, `application/triggers.py`; tests.

**Interfaces — Produces:** `ToolRunner(..., on_success: Callable[[str, Mapping[str, object], str], None] | None = None)`: tool, args, conversation id; called after a run whose output is not an error; it must not raise into the caller. `habits.HabitLog.note(...)` keeps only `set_light`/`set_climate` with `power`, and `play_music`/`control_music` reduced to playing or paused; ignores `SCHEDULER`, `SCENE_USER` and scene steps. `domain/habits.py`: `find_habit(entries, now) -> Habit | None` (pure: 4 of the last 7 days, within 20 min, median time). Trigger `HabitOffer`, checked once a day at 19:00: "Notei que você liga o ar por volta das 22 e 30. Quer que eu faça isso sozinho?" with `sim`/`nao`.

- [ ] Failing tests: 3 days is not a habit; times around midnight; an existing schedule within 30 min suppresses it; "não" silences 30 days; the log never holds more than 14 days; arguments never reach a log line. Commit `feat(habits): offer to do what the owner repeats`.

### Task 7: "Algo que eu deva saber?" and "atrasei uma hora"

**Files:** Create `application/anything.py`, `application/tools/anything.py`; modify `application/tools/routine_edit.py`, `catalog.py`, `domain/fast_path.py`, `deps.py`; tests.

**Interfaces — Produces:** `class AnythingToKnow(sources: Sequence[Callable[[], Awaitable[str | None]]])` with `compose() -> str`, each source guarded at 5 s, "Nada fora do normal." when empty; `take_missed` clears only after the text was composed. Tool `anything_to_know`, no arguments; fast path "algo que eu deva saber", "alguma novidade", "o que eu perdi". Tool `shift_today(minutes)`, 5 to 480, `requires_confirmation`, summary "Empurrar N tarefas de hoje em X minutos"; only Planejada tasks that start after now; one that would pass 23:59 stays and is named; a failure in the middle reports how many moved.

- [ ] Failing tests for each. Commit `feat(assistant): tell what matters now and push the day back`.

### Task 8: Docs and handoff

- [ ] `docs/handoff-notebook.md`: app presence by geofence (background location, sends only home/away), Hoje's `holiday` kind, `GET /presence`. `CLAUDE.md` Current state, `docs/jarvis/FEATURES.md`. Commit `docs(proactive): record the new features and the app's share`.
