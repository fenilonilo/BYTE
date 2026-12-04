# Plan 11 — Routine check-in, task editing and the 21:45 nudge (Notion write)

Context: the owner's anti-procrastination system (`~/Projetos/Organizacao/docs/rotina-design.md`,
read it) keeps the week in the Notion **Tasks** database: properties `Task` (title), `Data`
(date), `Início` (text "HH:MM"), `Duração (min)` (number), `Tipo` (Go, Corrida, ...), `Status`
(`Planejada` / `Feita` / `Mínima` / `Furou`), `Versão mínima`, `Notas`. Byte already reads it
(`adapters/notion/notion_routine.py`, `RoutineSourcePort`, tool `routine_tasks`). The owner wants
Byte to **mark, improve and change** tasks and schedules by voice, without opening Notion.

## Behaviour
- `RoutineTask` gains `id` (Notion page id; never shown to the model) .
- Port: extend `RoutineSourcePort` (or add `RoutineWriterPort` if cleaner) with
  `set_status(task_id, status)`, `update(task_id, *, day?, start?, minutes?, title?, minimum?,
  notes?)`, `create(day, start, minutes, title, kind, minimum, notes) -> RoutineTask`.
  Notion: `PATCH /v1/pages/{id}` with typed property payloads (match the property types the
  reader handles: check `_prop_text`), `POST /v1/pages` with `parent.database_id`. Short timeout,
  errors wrapped in a `DomainError`. In-memory adapter for tests.
- Tools (segment `agenda`; no confirmation: everything is reversible in Notion):
  - `checkin_task(task, status, day?)` — "fiz o Go" → Feita; "fiz só o mínimo da corrida" →
    Mínima; "furei o inglês" → Furou. `task` matches title or `Tipo` among the day's tasks
    (default today, `args.matches`/`same`); ambiguity → list. Result: "Go de hoje: Feita."
  - `edit_task(task, day?, new_day?, start?, minutes?, title?, minimum?, notes?)` — reschedule
    or rewrite content ("passa a corrida de hoje pra amanhã 7h", "melhora a versão mínima do
    Go: ..."). Result summarises what changed.
  - `create_task(day, start?, minutes?, title, kind, minimum?, notes?)`.
- Nudge (no model): `BYTE_ROUTINE_NUDGE_TIME` (default empty = off; owner will set `21:45`).
  A lifespan loop like `run_briefing` (30 s poll, once per day, id `nudge-YYYY-MM-DD`, hidden
  from owner reminder lists via `Reminder.is_owned`) reads today's tasks still `Planejada` and
  puts a spoken reminder: "Ainda falta hoje: Go, versão mínima 10 minutos; corrida, versão
  mínima 15 minutos caminhando." Nothing pending → nothing. The phone fallback of the reminder
  hub already sends it to the phone when no voice device takes it.
- Prompt: one short sentence: check-ins and schedule changes of the routine → these tools.
- Owner setup note (report it): the Notion integration needs "Update content" and "Insert
  content" capabilities.

## Tests
Notion payloads (status, date, text, number, create) with an HTTP fake like the existing Notion
tests; tools (matching by title and by Tipo, ambiguity, default today); nudge loop (fires once,
skips when nothing pending, respects time, idempotent id); in-memory contract.
