# Panel Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the web panel's look and layout (`frontend/`) to the approved mockups, keeping every function, the atom and the data modules unchanged.

**Architecture:** Rewrite `index.html` and `style.css` in place; `app.js` keeps its loaders, API calls and confirmation flow, and only its DOM-building/routing code changes to write into the new shell (home + orbit, one glass sheet with rail/head/body per area). Two new small modules hold the testable logic: `nav.js` (areas, screens, routing) and `controls.js` (date/time picker and segmented replacements for native widgets).

**Tech Stack:** static HTML/CSS, vanilla ES modules, `node --test`, Playwright MCP for screenshots, panel Docker image on `127.0.0.1:5500`.

**Spec:** `docs/superpowers/specs/2026-12-08-panel-redesign-design.md` (mockups in `docs/superpowers/specs/2026-12-08-panel-redesign/`: `home.html`, `inner-screens.html`).

## Global Constraints

- Only `frontend/` changes (PC-owned). No backend, API contract or `app/` change.
- `atom.js`, `atom-data.js` and the `#orb` canvas behaviour are untouched (idle, listening, thinking dive, speaking level).
- No framework, no build step, no new runtime dependency. Fonts: Exo 2, Orbitron (brand only), Geist Mono.
- Data modules untouched: `api.js`, `session.js`, `today.js`, `weather.js`, `documents.js`, `diagnostics.js`, `live.js`, `lynus*.js`, `panel-socket.js`, `project-term.js`, `server.js`, `time.js`, `wake.js`.
- `node --test frontend/tests/*.test.mjs` green after every task.
- Mock mode `?mock=1` works for every screen.
- Every control of the old panel still works; confirmations still go through `showPending`/`showPanelPending`.
- Preview only through Docker on port 5500 (owner rule): rebuild the panel compose with this worktree's `frontend/` as build context; never `python -m http.server`.
- Tokens copied from `inner-screens.html` `:root`: `--ac:#00ddf9`, `--ac-rgb:0,221,249`, `--vi:#9658ff`; `--c` is always an `r,g,b` triplet used as `rgb(var(--c))`.
- Status/health colours saturated (mockup lote-3 values: ok `#2bf0b0`, warn `#ffb547`, bad `#ff5c86`; ranges `#00e5a0→#00ddf9`, out `#ff3d6e/#ff6a3d`).
- Global reset `button{padding:0}`; no native date/time/month inputs or `<select>` visible.
- Mouse and keyboard only; hover previews stay. Escape closes popover first, then the sheet (not inside xterm).
- `prefers-reduced-motion`: no entrance, beam or ticker animation.
- Conventional Commits, English; UI copy pt-BR.

## Review Focus

1. Background refresh while the owner is using a screen (`inUse`, every 20 s `refreshAll`) — a re-render must not close an open picker, reset a typed field or jump the scroll. Test: Task 7 step "picker survives refresh".
2. App code setting a wrapped input's value (`$('#al-at').value = localInput(...)`, form `reset()` after submit) — the picker's visible text must follow. Test: Task 1 `mountPicker reflects external value`.
3. Confirmation requested by voice while an inner screen is open, or restored at sign-in (`showPanelPending(summary, null)`) — the strip shows above the composer without switching screens and still expires at 60 s. Test: Task 5 mock check.
4. A section in error/empty/loading state inside the new grid — skeleton, empty and `sectionError` keep card height and alignment. Test: Task 12 mock check with `api` failure (`?mock=1&fail=lights` if mock supports it; otherwise throw in devtools) per area.
5. Window narrower than 1200 px or shorter than 800 px — the grid stacks to one column, sheet scrolls inside `.body`, nothing escapes the sheet. Test: Task 12 screenshots at 1100×760.

## File map

| File | Responsibility |
|---|---|
| `frontend/nav.js` (new) | `AREAS`, `SCREENS`, `areaOf`, `screenOf` — pure routing data |
| `frontend/controls.js` (new) | date math + `mountPicker`, `mountSeg` |
| `frontend/tests/nav.test.mjs`, `controls.test.mjs` (new) | unit tests |
| `frontend/index.html` | new shell + all screens' static markup |
| `frontend/style.css` | rewritten: tokens, components, shell, screens |
| `frontend/app.js` | routing (`showView`), previews, composer modes, per-section renderers |
| `frontend/art.js` | kept only if a screen still uses it (Task 12 decides) |

Alignment check used by every visual task (paste into Playwright `browser_evaluate` with the screen open):

```js
() => { const bad = [], sheet = document.querySelector('.sheet')?.getBoundingClientRect();
  document.querySelectorAll('.view.on button, .view.on .icon-btn').forEach((b) => {
    const s = b.querySelector(':scope>svg'); if (!s || b.textContent.trim()) return;
    const B = b.getBoundingClientRect(), S = s.getBoundingClientRect();
    if (Math.abs(S.left + S.width / 2 - B.left - B.width / 2) > 1 || Math.abs(S.top + S.height / 2 - B.top - B.height / 2) > 1) bad.push('icon ' + b.className); });
  document.querySelectorAll('.view.on .card').forEach((c) => { const r = c.getBoundingClientRect();
    if (sheet && (r.left < sheet.left || r.right > sheet.right)) bad.push('escapes ' + c.className); });
  return bad.length ? bad : 'ok'; }
```

---

### Task 1: `controls.js` — picker and segmented replacements

**Files:**
- Create: `frontend/controls.js`, `frontend/tests/controls.test.mjs`

**Interfaces:**
- Produces:
  - `monthCells(year: number, month0: number): Date[]` — whole weeks Sunday-first covering the month (35 or 42 cells, never an all-next-month row).
  - `formatValue(d: Date, mode: 'datetime'|'date'|'time'|'month'): string` — `YYYY-MM-DDTHH:MM`, `YYYY-MM-DD`, `HH:MM`, `YYYY-MM` (same strings the native inputs gave; `localInput` in `app.js` already produces the datetime form).
  - `parseValue(s: string, mode): Date` — inverse; empty string → now.
  - `wrapScroll(top: number, set: number): number` — loop columns: `< set*0.5` → `+set`, `> set*1.5` → `-set`, else unchanged; `set === 0` → unchanged.
  - `mountPicker(input: HTMLInputElement, mode): void` — hides the native input (stays in the form as the value holder), inserts `.dt` (field button + popover) after it; picking writes `input.value` and dispatches `input` and `change`; writing `input.value` from code repaints the field (override the instance's `value` property, calling the prototype setter); form `reset` repaints. Popover per mockup lote 3: month grid with prev/next + Limpar/Hoje (date modes), hour column 0–23 and minute column step 5 (time modes), three copies per column with `wrapScroll`, opens left/right and up/down to stay on screen, closes on outside click and Escape, `.card:has(.dt.open){z-index:30}`. Month mode shows a 12-month grid instead of days.
  - `mountSeg(select: HTMLSelectElement): void` — hides the select, renders `.seg` buttons from its options with the sliding `.ind`; clicking sets `select.value` and dispatches `change`; external `select.value` writes repaint.

- [ ] **Step 1: Write failing tests** in `frontend/tests/controls.test.mjs` (pure functions only; DOM mounting is verified visually in Task 7):

```js
import test from 'node:test'; import assert from 'node:assert/strict';
import { monthCells, formatValue, parseValue, wrapScroll } from '../controls.js';
test('monthCells december 2026 is 5 weeks from Nov 29', () => {
  const c = monthCells(2026, 11); assert.equal(c.length, 35);
  assert.equal(c[0].getDate(), 29); assert.equal(c[34].getDate(), 2); });
test('monthCells february 2026 starts on its first Sunday', () => {
  const c = monthCells(2026, 1); assert.equal(c[0].getMonth(), 1); assert.equal(c.length, 28); });
test('formatValue/parseValue round-trip every mode', () => {
  const d = new Date(2026, 11, 8, 8, 5);
  assert.equal(formatValue(d, 'datetime'), '2026-12-08T08:05');
  assert.equal(formatValue(d, 'date'), '2026-12-08');
  assert.equal(formatValue(d, 'time'), '08:05');
  assert.equal(formatValue(d, 'month'), '2026-12');
  for (const m of ['datetime', 'date', 'time', 'month']) assert.equal(formatValue(parseValue(formatValue(d, m), m), m), formatValue(d, m)); });
test('wrapScroll keeps the middle copy', () => {
  assert.equal(wrapScroll(100, 864), 964); assert.equal(wrapScroll(1400, 864), 536);
  assert.equal(wrapScroll(900, 864), 900); assert.equal(wrapScroll(5, 0), 5); });
```

- [ ] **Step 2:** `node --test frontend/tests/controls.test.mjs` → FAIL (module missing).
- [ ] **Step 3:** Implement the four pure functions and the two `mount*` functions in `frontend/controls.js` (no import of `app.js`; DOM code guarded so importing under node does not touch `document`).
- [ ] **Step 4:** `node --test frontend/tests/*.test.mjs` → all PASS.
- [ ] **Step 5:** Commit `feat(panel): add themed date picker and segmented controls`.

### Task 2: `nav.js` — areas, screens, routing

**Files:**
- Create: `frontend/nav.js`, `frontend/tests/nav.test.mjs`

**Interfaces:**
- Produces:
  - `AREAS: { apps, devices, memory, settings }` each `{ label: string, screens: string[] }` — labels `Aplicativos`, `Casa`, `Memória`, `Ajustes`; screens in rail order: apps `today, agenda, finance, alerts, music, weather, lists, docs, health`; devices `lights, climate, cameras`; memory `memory, agent, term`; settings `diag, settings`. (`data-view` values stay `apps/devices/memory/settings` — `app.js` already uses them.)
  - `SCREEN_EL: Record<screen, string>` — the existing element id per screen: `sec-today … sec-health`, `term → pane-term`, `diag → sec-diag`.
  - `areaOf(screen): string|null`.
  - `screenOf(target: string|null, area: string, sectionId?: string): string` — target `'#sec-lights'`/`'#pane-term'` → its screen; a target inside a section (`'#fin-bills'`) resolves through `sectionId` (the caller passes `$(target).closest('.view').id`); `null` or unknown → the area's first screen.
- [ ] **Step 1: Failing tests:** `areaOf('cameras') === 'devices'`; `screenOf('#pane-term','memory') === 'term'`; `screenOf('#sec-diag','settings') === 'diag'`; `screenOf(null,'apps') === 'today'`; `screenOf('#fin-bills','apps','sec-finance') === 'finance'`; `screenOf('#nope','devices') === 'lights'`; every `SCREEN_EL` value is unique; every screen belongs to exactly one area.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** all tests PASS.
- [ ] **Step 5:** Commit `feat(panel): add area and screen routing table`.

### Task 3: Design system CSS and the shell

**Files:**
- Modify: `frontend/style.css` (rewrite), `frontend/index.html` (shell only), `frontend/app.js` (`showView`, `trackSections` removal, nav wiring)

**Interfaces:**
- Consumes: `AREAS`, `SCREEN_EL`, `areaOf`, `screenOf` (Task 2).
- Produces:
  - DOM: `#app[data-view]` (`home` or an area), `#app[data-screen]`; top bar `.top` with `.brand`, `nav#holo-nav` (glass pill, `a[data-view]` for home/apps/devices/memory/settings, sliding `.pill`, `#fn-badge` on Aplicativos), chips (`#next-alert`, `#wx-chip`, `#srv-chip`, clock `#clock`, `#agent-state`); `.sheet` with `aside.rail` (`#rail`: back button, one `[data-area]` group per area with `button.item[data-screen]` and `.n` counts, voice-hint foot), `.main` with `header.head#head` and `.body#console` holding every section as `.view[data-screen]`.
  - `showView(name: string, target: string|null = null): void` — same signature and callers as today. Sets `data-view`; for an area resolves the screen with `screenOf`, marks `.view.on`, rail item `on`, nav `aria-current`, rebuilds `#head` from the view's `data-title`, `data-sub` and its `.head-actions` children (moved, not cloned, so listeners survive), restarts `.rise` animations, focuses `#term-input` when screen is `term` and pointer is fine. `'home'` hides the sheet.
  - `showScreen(screen: string): void` — `showView(areaOf(screen), '#'+SCREEN_EL[screen])`.
  - CSS components from the mockups: tokens, `.card/.card-h/.card-b/.eyebrow`, `.beam`, `.rise`, `.btn/.btn.pri/.icon-btn`, `.chip(.ok/.warn/.bad/.pulse)`, `.seg/.ind`, `.sw`, `.range` (uses existing `--fill` from `rangeFill`), `.in`, `.field`, `.row/.ico`, `.tile`, `.grid` 12-col with `.s3/.s4/.s6/.s8/.s12`, `.stack`, skeleton/empty/section-error/pending restyled, `.dt` picker styles.
- [ ] **Step 1:** Rewrite `style.css` foundation (tokens, reset incl. `button{padding:0}`, components, shell, sheet geometry left/right 32 top 84 bottom 24 radius 26, reduced-motion block). Old screen-specific CSS is dropped; screens get their CSS in Tasks 6–11.
- [ ] **Step 2:** Restructure `index.html`: new top bar and nav; move each existing `<section>` into `.body` as `.view` with `data-screen`, `data-title`, `data-sub` (copy from the mockup heads), keeping all existing ids and inner markup for now; delete `.holo-act`, `.holo-foot`, `.holo-stripes`, drawer head/index. Keep gate, `#tpl-pending`, `#doc-viewer`, art defs.
- [ ] **Step 3:** In `app.js`: import `nav.js`; replace `showView`, delete `trackSections`, `VIEW_TITLE`, `renderActivity` call sites (Task 4 replaces it), drawer-close wiring; rail and back-button wiring; nav click on the open area returns home (as today); Escape closes `.dt.open` first, then the sheet. `watchMusicSection` observes `#sec-music` becoming `.on` instead of intersecting (MutationObserver or a call from `showView`).
- [ ] **Step 4:** `node --test frontend/tests/*.test.mjs` PASS. Build the panel image from this worktree, open `http://localhost:5500/?mock=1`, sign in, click every nav area and every rail item: each screen shows inside the sheet (content still unstyled is fine), Escape returns home, atom visible on home. Screenshot home.
- [ ] **Step 5:** Commit `feat(panel): new shell with area nav, rail and glass sheet`.

### Task 4: Home — orbit menu and live previews

**Files:** Modify `frontend/index.html` (home block), `frontend/style.css`, `frontend/app.js`

**Interfaces:**
- Consumes: `showScreen` (Task 3); `state.*` already filled by the loaders.
- Produces: `#orbit` button (40 px, beam) under the atom; `.orbit` ring with 8 `.opt[data-screen]` in mockup order and colours (`home.html`: today `0,221,249`, devices/lights `255,196,107`, music `94,224,160`, agenda `103,160,255`, finance `150,88,255`, cameras `255,122,138`, alerts `255,160,90`, weather `127,179,213` — take the label/order from `home.html`); `.prev-layer` side columns with one `.pv[data-screen]` per option; `renderPreviews(): void` replacing `renderActivity` (called from the 1 s tick; writes only changed text), using the same strings `renderActivity` built (music, home lights/ac, today `nextLine`, bills `billsLine`, finance total, weather) plus the agenda's next events and alerts' next items.
- [ ] **Step 1:** Port the orbit markup/CSS/JS from `home.html` (open/close with spring, hover beam line, sticky preview: shows on option hover, stays while the pointer moves into the preview column, hides on leaving both; click option or preview row → `showScreen`). Escape closes the ring.
- [ ] **Step 2:** Implement `renderPreviews`; delete `renderActivity`.
- [ ] **Step 3:** Mock check: open ring, hover each option, preview shows real mock values, moving into the preview never covers a neighbour icon; screenshot next to `home.html`.
- [ ] **Step 4:** tests PASS; Commit `feat(panel): orbit menu with live previews on home`.

### Task 5: Composer, toast, pending strip, Lynus

**Files:** Modify `frontend/index.html` (`#pane-core`), `frontend/style.css`, `frontend/app.js` (`addMsg`, `showPanelPending`, `renderLynus`)

**Interfaces:**
- Produces: one composer element (existing `#chat-form`, `#chat-input`, `#talk`, `#voice`, `#to-byte/#to-lynus`, `#lynus-phase`, `#lynus-stop`) restyled as the mockup bar; `#app:not([data-view=home])` renders it compact at the sheet foot (CSS only, same element) with a `.state-dot` mirroring `setAgent`. `#transcript`/`#lynus-log` on home sit above the bar; on inner screens only the last message shows as a toast `.toast` above the compact bar (auto-hide 8 s, close button; hover keeps it). `#global-pending` moves next to the composer; `showPanelPending(summary, null)` no longer calls `showView('apps')`.
- [ ] **Step 1:** Markup/CSS for both composer modes and the toast; atom canvas hidden off home (`visibility:hidden`, not removed).
- [ ] **Step 2:** `app.js`: remove the `showView('apps')` line in `showPanelPending`; toast driven from `addMsg`; Lynus log follows the same placement.
- [ ] **Step 3:** Mock checks: send a chat on home and on Luzes (toast shows reply); trigger a pending confirmation from chat (mock `add_expense`/`delete_event` path) on an inner screen → strip above the compact bar, Confirm and Cancel work, the screen does not change; switch to Lynus and back. Talk button states unchanged.
- [ ] **Step 4:** tests PASS; Commit `feat(panel): compact composer, reply toast and pending strip on inner screens`.

### Task 6: Casa — Luzes, Clima, Câmeras

**Files:** Modify `frontend/index.html` (three views), `frontend/style.css`, `frontend/app.js` (`loadScenes`, `lightRow`, `renderLights`, `climateBlock`, `renderClimate`, `loadCameras`, `camFrame`, live view wiring)

**Interfaces:** Consumes Task 3 components. Renderers keep names and data; output matches `inner-screens.html` views `luzes`, `clima`, `cams`.
- Luzes: scenes as `.scene` cards (existing `runScene`), lamp cards with `.sw` (calls existing `setLight` power) and `.range` brightness; head action "Apagar tudo" = `Promise.allSettled` of `setLight(name,{power:false})` for lit lamps via `runAction('lights', …)`.
- Clima: dial (thermostat ring, ± buttons → existing climate calls), Modo and Ventilação `.seg` only for values the adapter exposes; drop mockup cards without data ("uso hoje", "rotinas") unless `state.climates` carries them.
- Câmeras: live view card (`#cam-live*`, PTZ `#cam-ptz`) left, camera list + recent snapshots right, chip `.pulse` "ao vivo"; columns end at the same height.
- [ ] **Step 1–3:** markup, CSS, renderer changes per screen.
- [ ] **Step 4:** Mock: each screen screenshot vs mockup; alignment check returns `ok`; toggle a lamp, change brightness, run a scene, ± temperature, open/close live view.
- [ ] **Step 5:** tests PASS; Commit `feat(panel): redesign Casa screens`.

### Task 7: Hoje, Agenda, Alertas (+ pickers)

**Files:** Modify `frontend/index.html`, `frontend/style.css`, `frontend/app.js` (`todayRow`, `renderToday`, `showWeek`, `showDayCard`, `eventRow`, `paintCalendar`, `loadAgenda`, `reminderRow`, `loadReminders`, `loadActions`, `submitAlert`, `submitEvent`, `wire`)

**Interfaces:** Consumes `mountPicker`, `mountSeg` (Task 1).
- Hoje: timeline rows (mockup `hoje`), "agora" line from `markerIndex`, task status `.seg` (`TASK_STATUSES`), right card Progresso+Semana merged (ring + 7 bars from `showWeek` data), head `.seg` Dia/Card Go/Corrida → `showDayCard`.
- Agenda: day column card with internal scroll (`height: calc(100vh - 252px)`), hour rows 56 px, event blocks positioned by start/end, compact single-line block when < 50 px, now-line only when within the shown range; right: month calendar (`#agenda-cal`, events dotted) + new-event form; head: day nav (`#day-prev/#day-next`, `#agenda-date` as date picker, Hoje).
- Alertas: three groups (precisa de atenção / lembretes e alarmes / ações agendadas) with chips and actions; form: `#al-text`, `#al-at` → `mountPicker(…,'datetime')`, `#al-kind` → `mountSeg`; briefing card with `#briefing-btn`.
- Pickers: `#al-at` datetime, `#ev-time` time, `#agenda-date` date, `#ex-date` date (Finanças form, mounted here once for all).
- [ ] **Step 1–3:** markup, CSS, renderers; mount pickers/segs in `wire()`.
- [ ] **Step 4 (picker survives refresh):** Mock: open the `#al-at` picker, wait 25 s (one `refreshAll` + reminders refresh) → popover still open, chosen value kept; create a reminder → field text resets to the new default; create and delete an event; hour/minute columns loop both ways.
- [ ] **Step 5:** screenshots + alignment check `ok`; tests PASS; Commit `feat(panel): redesign Hoje, Agenda and Alertas`.

### Task 8: Finanças, Música, Tempo

**Files:** Modify `frontend/index.html`, `frontend/style.css`, `frontend/app.js` (`loadFinance`, `renderSummary`, `renderBills`, `renderCards`, `loadMoney`, `submitExpense`, `renderMusic`, `tickMusic`, `loadDevices`, music search/playlists, `weatherNow`, `weatherHours`, `weatherDays`, `renderWeather`)

- Finanças: 3 stat tiles with number ticker (gasto, entrou, saldo — from `renderSummary` data), daily bar chart + per-category bars, Contas a pagar, Cartões with brand colour by card name (Nubank `#820ad1`, Inter `#ff7a00`, fallback accent gradient), `#finance-month` → `mountPicker(…,'month')` shown as a `.seg` of the previous and current month plus picker; new-expense form opens from the head action "+ Novo gasto" in a popover/card (`#expense-form`, `#ex-*`).
- Música: mockup `musica` view; `#music-kind` → `mountSeg`; devices list, search, playlists, now playing with progress (`tickMusic`).
- Tempo: hero (icon, temp, condition, max/min, sensação), hourly area chart from `weather.js chart()`, 4 tiles (umidade, vento, UV, chuva — only those `state.weather` carries), 7-day `.fd` cards with `rangeBar` and rain chance with a droplet SVG (no `☂`); `#wx-home` kept; drop "Aqui (celular)"/"Outra cidade" unless the panel already has them.
- [ ] **Step 1–3:** markup, CSS, renderers. **Step 4:** mock checks (add expense with confirmation, switch month, search and play, weather screen) + screenshots + alignment `ok`. **Step 5:** tests PASS; Commit `feat(panel): redesign Finanças, Música and Tempo`.

### Task 9: Listas, Documentos, Saúde, document viewer

**Files:** Modify `frontend/index.html`, `frontend/style.css`, `frontend/app.js` (`loadLists`, `loadDocuments`, `openDocument`, `downloadDocument`, `renderHealth`, `refText`)

- Listas: one card per list side by side (`.s6`), add row, check rows, progress bar pinned to the card bottom (`margin-top:auto`), cards same height.
- Documentos: 3-col doc cards with status chip (`STATUS_WORD`), shimmer bar while working, Abrir/PDF/Tentar de novo/delete per status; head `.seg` Todos/Prontos/Em andamento filters client-side; empty "Peça um documento ao Byte" card. `#doc-viewer` restyled glass.
- Saúde: `.ex` cards with `.refbar` (vivid colours from Global Constraints), chip alto/baixo/normal, head chip "N fora da referência".
- [ ] **Step 1–3:** markup, CSS, renderers. **Step 4:** mock checks (toggle an item, add an item, open a document, filter) + screenshots + alignment `ok`. **Step 5:** tests PASS; Commit `feat(panel): redesign Listas, Documentos and Saúde`.

### Task 10: Memória area — Memória, Agente, Terminal

**Files:** Modify `frontend/index.html`, `frontend/style.css`, `frontend/app.js` (`loadMemories`, agent section, `showProject`, `startProjectTerm`)

No mockup: design in the same system before coding. Memória: searchable list of facts as `.row` cards with delete, grouped by date. Agente: the agent facts/settings the section shows today, as cards. Terminal: full-height card (same geometry as the Agenda day card) with header (project title `#term-title`, `#term-clear`), xterm filling it (`fit` on resize and on `showView` into `term`), `#term-form` input bar at the bottom.
- [ ] **Step 1:** Build a static mockup of the three screens in `.superpowers/brainstorm/` using `inner-screens.html` as base; screenshot; show the owner; adjust until approved.
- [ ] **Step 2–3:** implement. **Step 4:** mock: memory list renders and deletes; terminal accepts `help`; opening a project by voice (`showView('memory','#pane-term')`) lands on Terminal. Alignment `ok`. **Step 5:** tests PASS; Commit `feat(panel): redesign Memória area`.

### Task 11: Ajustes — Diagnóstico, Configurações — and the gate

**Files:** Modify `frontend/index.html`, `frontend/style.css`, `frontend/app.js` (`diagRow`, `renderDiagnostics`, `loadSpeaker`, `setWakeUi`, gate markup)

Diagnóstico: summary ring (ok count / total), problems first as rows with status chip and reason (`withReason`), others collapsed (`#diag-off*`), `#diag-refresh`, `#diag-when`. Configurações: cards for escuta ativa (`#wake-toggle` as `.sw`), volume do servidor (`#speaker-volume` `.range` + `#speaker-out`), sessão (`#logout`). Gate: centred glass card over the dark background with `#gate-orb`, token field, error line, same ids.
- [ ] **Step 1:** static mockup first, owner approval (as Task 10 step 1).
- [ ] **Step 2–3:** implement. **Step 4:** mock checks (refresh diagnostics, toggle wake, move volume, sign out and back in) + alignment `ok`. **Step 5:** tests PASS; Commit `feat(panel): redesign Ajustes and the sign-in gate`.

### Task 12: Cleanup, responsive, reduced motion, full verification

**Files:** Modify `frontend/style.css`, `frontend/index.html`, `frontend/app.js`, possibly delete unused `frontend/art.js` pieces

- [ ] **Step 1:** Remove dead CSS selectors and markup from the old layout (grep each old class: `holo-`, `drawer`, `index`, `art-btn` if unused); drop `art.js` exports no screen uses (delete the file if none).
- [ ] **Step 2:** Below 1200 px: `.grid` children span 12; sheet insets 16; nav labels collapse to icons under 900 px. Reduced motion block verified with Playwright `emulateMedia({reducedMotion:'reduce'})`.
- [ ] **Step 3:** Error/empty states (Review Focus 4): in mock, force one loader per area to fail and screenshot — cards keep alignment, retry works.
- [ ] **Step 4:** Screenshots of every screen at 1600×900 and 1100×760; alignment check `ok` on every screen.
- [ ] **Step 5:** `node --test frontend/tests/*.test.mjs` PASS; rebuild the panel image against the real server (no `?mock`), sign in, open each screen, run one action per section (toggle a light, create and delete a reminder, open a document). Report anything the real data breaks.
- [ ] **Step 6:** Commit `refactor(panel): drop the old layout and finish responsive states`.
