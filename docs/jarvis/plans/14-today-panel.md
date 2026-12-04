# Plan 14 — "Hoje": the visual timeline of the day (panel)

The owner wants to SEE the day's actions in Byte and act on them.

## API
`GET /api/v1/today` → `{"date": "YYYY-MM-DD", "items": [ {"time": "HH:MM" | null, "kind":
"event" | "task" | "reminder" | "alarm" | "action" | "alert" | "bill", "title": str,
"detail": str | null, "status": str | null, "id": str | null} ]}` sorted by time (untimed
first). Sources, read concurrently, each failing source simply missing (and listed in a
`"unavailable": [source]` field):
- calendar events today; Notion tasks today (status, minimum as detail, id = page id for
  check-in); owner reminders/alarms today; scheduled actions due today (incl. recurring);
  block alerts configured for today (if `BYTE_BLOCK_ALERTS` exists in the tree); unpaid bills
  due today (if the finance port has `bills`).
`POST /api/v1/today/tasks/{id}/status` `{"status": "Feita" | "Mínima" | "Furou" | "Planejada"}`
→ through the `checkin_task`-equivalent port call (Plan 11). Document both in
`docs/web-api-contract.md`.

## Panel (`frontend/`, vanilla JS, existing style — read `app.js`, `index.html`, `style.css`)
- New first section "Hoje": a vertical timeline (time column + card) with an icon per kind, the
  current-time marker, past items dimmed, tasks with three small buttons Feita / Mínima / Furou
  (current status highlighted), bills in the finance colour. Refreshes with the other sections
  and on `/ws/panel` pushes if any. Empty day → friendly empty state. Mock data in `api.js`.
- Add a small "Card do dia" button that calls the `today_card` content through a new
  `GET /api/v1/today/card?front=go|corrida` (if Plan 12 is in the tree).
- Accessible: buttons with aria-labels, keyboard focus, no colour-only status.
- Add a `frontend/tests/today.test.mjs` for any pure helper (sorting/grouping) in a separate
  module like `time.js`.

## Tests
Route aggregation with in-memory adapters, a failing source, sorting, status route; JS helper
test (cannot run on Node 18 here — keep it simple and `node --check` it).
