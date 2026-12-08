# Panel redesign — design

Date: 2026-12-08 · Branch: `fenilonilo/visual-byte` · Owner machine: PC (`frontend/` only)

Approved mockups (static, self-contained HTML, open in a browser):

- `2026-12-08-panel-redesign/home.html` — the home screen.
- `2026-12-08-panel-redesign/inner-screens.html` — every inner screen of the Casa and
  Aplicativos areas, plus the date/time picker (Alertas → Quando, Agenda → Início).

Both mockups are the visual source of truth. Their atom is a 2D placeholder; the real panel
keeps `atom.js`.

## Intent

The owner finds the current panel ugly and hard to use: too much information on the first
screen, panels badly laid out and misaligned, weak components. The goal is a panel that is
calm on first sight, organised by area, aligned on a grid, with polished components and
motion in the style of the component libraries the owner collects (Magic UI, React Bits,
Motion…), ported to plain CSS and vanilla JS.

Success, in the owner's words: "mais bonito, organizado e fácil de mexer", at the quality of
the approved home screen.

## Goals

- Home shows only: brand, glass nav, a few status chips, the atom, a small orbit button and
  the composer. Everything else is one click away.
- Every function lives on an inner screen of one of four areas, reached from the nav or the
  orbit menu.
- One design system (tokens + components) used everywhere; no one-off styles.
- Every inner screen aligns to a 12-column grid inside one glass sheet; card bottoms line up.
- Motion: entrance stagger, beam borders, sliding segmented indicators, number tickers,
  springy popovers. Respects `prefers-reduced-motion`.

## Non-goals

- No change to the backend, the API contract (`docs/web-api-contract.md`) or the data
  modules (`api.js`, `session.js`, `today.js`, `weather.js`, `documents.js`,
  `diagnostics.js`, `live.js`, `lynus*.js`, `panel-socket.js`, `project-term.js`,
  `server.js`, `time.js`, `wake.js`).
- No new feature. Every control in the current panel keeps working; nothing is added that the
  API does not already serve.
- No framework, no build step, no npm runtime dependency (CLAUDE.md).
- The Android app (`app/`) is not touched.

## Anti-goals (a failure even if it works)

- The atom changes in any way: `atom.js`, `atom-data.js`, its canvas, its states (idle,
  listening, thinking dive, speaking level) and its size/position relative to the composer.
- A function from the old panel disappears or loses its confirmation flow
  (`showPending`/`showPanelPending`).
- Native browser widgets that clash with the theme (white date pickers, default selects).
- Misalignment: icons off-centre in their buttons, cards in one row with different bottoms
  without a reason, content escaping the sheet.

## Constraints

- `frontend/` is owned by the PC (env guard). Static files only; served by the panel's Docker
  image (`cd frontend && docker compose up -d --build`, port 5500 per owner memory — never
  `python -m http.server`).
- `node --test frontend/tests/*.test.mjs` stays green.
- Mock mode (`?mock=1`) keeps working; it is the way to review screens without the server.
- Fonts already loaded: Exo 2, Orbitron (brand only), Geist Mono. xterm vendored.
- Accessibility basics kept: skip link, `aria-live` regions, labels, focus order, Escape
  closes the open sheet/popover, keyboard reaches every control.
- Token handling unchanged (gate, device session; nothing new stored).

## Approaches

- **A. Rebuild in place (chosen by the owner).** Rewrite `index.html` and `style.css` to the
  mockups; change only the DOM-building parts of `app.js` so the existing load/render
  functions write into the new structure. Data modules and tests untouched. Work area by
  area, screenshot each against the mockup.
- B. Parallel `frontend/v2/`, switch at the end. Rejected: duplicates everything and the
  switch is a second project.

## Design

### Tokens

From the mockups (`:root` in `inner-screens.html`): `--ac:#00ddf9` (accent), `--ac-rgb`,
`--vi:#9658ff`, ok/warn/bad colours, glass fills and line colours, radius `--r`, easing
`--ease`, `--spring`. Per-element colour is `--c` as an `r,g,b` triplet, always used as
`rgb(var(--c))` / `rgba(var(--c),a)`. Health and status colours are saturated, not pastel
(owner feedback).

### Components (port from the mockups)

glass `.card` (header `.card-h` with `.eyebrow`, body `.card-b`), `.beam` animated conic
border (`@property --a`), `.rise` entrance stagger (`--i`), `.btn`/`.btn.pri`/`.icon-btn`,
`.chip` (ok/warn/bad/pulse), `.seg` segmented with sliding `.ind`, `.sw` switch, `.range`
slider, `.in` text input, `.field`, `.row`/`.ico` list rows, `.tile`, number ticker
(`data-count`), bar charts, ring progress (`@property --p`), `.refbar` reference range,
`.prog-line`, and the date/time picker `.dt` (below).

Global reset: buttons get `padding:0` (the UA padding pushed icons off-centre).

### Shell

- **Top bar:** brand `BYTE` + version left; glass pill nav centre with beam and a sliding
  active pill: Início · Aplicativos (badge = alerts count) · Casa · Memória · Ajustes; status
  chips right: next alert, weather, clock, agent state (existing `#next-alert`, `#wx-chip`,
  `#clock`, `#agent-state`, `#srv-chip` data).
- **Home (`data-view="home"`):** atom centred; below it a 40 px orbit button with beam.
  Clicking it opens 8 options on a ring (Hoje, Casa, Música, Agenda, Finanças, Câmeras,
  Alertas, Tempo — see `home.html` for order and colours). Hovering an option shows a live
  preview in a fixed side column outside the ring (so it never covers a neighbour icon) and
  keeps it while the pointer travels to it; clicking an option or a preview item opens that
  inner screen. Composer bar at the bottom: mic (the existing talk/voice button and its
  states) + input + Byte/Lynus switch + send. The transcript appears above the composer as
  today.
- **Inner screens:** one fixed glass `.sheet` (left/right 32, top 84, bottom 24, radius 26,
  beam). Left `.rail`: back to Início, the area's items with counts, voice hint at the foot.
  Right: `.head` (title, subtitle, actions from the screen) and `.body` with the 12-col
  `.grid`. Escape or "Início" closes back to home. The nav switches area; the rail switches
  screen within it.

- **Compact composer on inner screens (owner's choice):** a thin bar at the foot of the
  sheet: mic (same talk button/voice states), input, send, Byte/Lynus switch, and a small
  dot showing the agent state (idle/listening/thinking/speaking). The reply appears as a
  floating toast above the bar (last reply, dismissable, auto-hides). The big atom is shown
  only on home; its canvas may pause while hidden and resumes unchanged on return. Home and
  the compact bar share one chat state (same conversation, same transcript).
- **Global pending confirmation** (`showPanelPending` with no section, `#global-pending`):
  shown as a strip directly above the composer, on home or above the compact bar on an inner
  screen. It no longer forces a screen open. Builder's call on look; behaviour (confirm,
  cancel, 60 s expiry handled server-side) unchanged.
- **Lynus:** `#lynus-log` and `#lynus-phase`/`#lynus-stop` sit above the composer on home
  (where the transcript sits) and in the toast area of the compact bar. Opening a project by
  voice keeps today's behaviour: it opens Memória › Terminal.
- **Input:** mouse and keyboard only (owner's answer). The panel is for PC/laptop; the phone
  uses the Android app. Hover previews stay; small screens must not break, nothing more.

### Areas and screens

| Area | Screens (rail order) | Mockup |
|---|---|---|
| Casa | Luzes, Clima, Câmeras | inner-screens |
| Aplicativos | Hoje, Agenda, Finanças, Alertas, Música, Tempo, Listas, Documentos, Saúde | inner-screens |
| Memória | Memória, Agente, Terminal | none — builder designs in the same system |
| Ajustes | Diagnóstico, Configurações | none — builder designs in the same system |

Each mockup screen maps to an existing section; keep its data and actions:

| Screen | Existing section / functions |
|---|---|
| Luzes | `#sec-lights`, `loadScenes`, `renderLights`, `lightRow` |
| Clima | `#sec-climate`, `climateBlock`, `renderClimate` |
| Câmeras | `#sec-cameras`, `loadCameras`, `snapshot`, live view (`startLive`, `holdMove`…) |
| Hoje | `#sec-today`, `renderToday`, `showWeek`, `showDayCard` (Dia / Card Go / Corrida) |
| Agenda | `#sec-agenda`, `loadAgenda`, `paintCalendar`, `shiftDay`, `submitEvent` |
| Finanças | `#sec-finance`, `loadFinance`, `loadMoney`, `renderSummary/Bills/Cards`, `submitExpense` |
| Alertas | `#sec-alerts`, `loadReminders`, `loadActions`, `submitAlert`, briefing |
| Música | `#sec-music`, `renderMusic`, search, playlists, devices |
| Tempo | `#sec-weather`, `renderWeather`, `weatherHome` |
| Listas | `#sec-lists`, `loadLists` |
| Documentos | `#sec-docs`, `loadDocuments`, `openDocument` (`#doc-viewer` dialog) |
| Saúde | `#sec-health`, `renderHealth` |
| Memória / Agente | `#sec-memory`, `#sec-agent`, `loadMemories` |
| Terminal | `#pane-term`, `project-term.js` (xterm keeps working, fit on resize) |
| Diagnóstico / Configurações | `#sec-diag`, `#sec-settings`, `loadDiagnostics`, `loadSpeaker`, wake toggle, sign out |

Mock data in the mockups is illustrative; the real values come from the existing loaders. A
mockup element with no backing data is dropped (e.g. if the API has no "uso hoje" for the air
conditioner, that card goes).

Mockup controls, decided (my calls, from the builder check):

- **Dropped, no API:** "+ Nova lista" (Listas), "+ Novo" (Hoje), "Aqui (celular)" and
  "Outra cidade" (Tempo). If `where_am_i`/city search already exist in the panel today, keep
  them; otherwise drop.
- **Kept, composed from existing calls in the browser:** "Apagar tudo" (one `setLight` per
  lamp, concurrent), Documentos filter by status (client-side filter), month switch in
  Finanças (the existing month loader). These are part of the approved look, not new
  features: no new endpoint, no logic beyond calling what exists.

Screens with variable content keep their states: skeleton while loading, empty state,
section error with retry, pending confirmation — restyled, same behaviour.

### Date/time picker

Replaces every native date/time input: `datetime-local`, `time`, `date` (`#ex-date`,
`#agenda-date`) and `month` (`#finance-month`) — modes date+time, time, date, month. Native
`<select>`s (`#al-kind`, `#music-kind`) become `.seg` segmented controls (my call: no native
widget may clash with the theme). A field button (mono text + calendar/clock icon)
opens a glass popover: month grid with prev/next and Limpar/Hoje (date mode), and two
scrolling columns for hour and minute (minutes in steps of 5) that loop infinitely (three
copies of the set; wrap to the middle copy on scroll). Opens left/right and up/down to stay
on screen; closes on outside click and Escape; raises its card above neighbours while open.
It must still give the form the same value the old input did (`localInput` format), so
`submitAlert` / `submitEvent` are unchanged. Keyboard: the field is a button; arrow keys in
the columns are the builder's call.

### Gate and document viewer

The token gate (`#gate`) and the document viewer (`#doc-viewer`) are restyled with the same
tokens and glass; behaviour unchanged.

## Left to the builder

- How to restructure `app.js` render code (keep function names where tests or other modules
  reference them; keep ids that `app.js` queries, or update both sides together).
- Memória, Agente, Terminal, Diagnóstico, Configurações layouts, following the system.
- Responsive behaviour below ~1200 px wide (the mockups target 1600×900; the sheet should
  stack the grid to one column on narrow screens rather than overflow).
- Whether the old `art.js` 3D objects survive (only if a new screen uses them).
- Removing dead CSS/markup of the old layout (holo-act, stripes, drawer).

## Verification

- `node --test frontend/tests/*.test.mjs` green.
- Each area screenshot in mock mode (Playwright) next to the mockup; aligned, nothing
  escaping the sheet, icons centred.
- Real server smoke over the panel Docker image: sign in, open each screen, one action per
  section (toggle a light, create and delete a reminder, open a document).
