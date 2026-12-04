# Plan 04 — Scheduled and recurring actions

Goal: "desliga a luz em 30 minutos", "liga o ar às 18h", "todo dia útil às 6h50 liga a luz do
quarto", "toca minha playlist de foco às 9". Firing never calls the model.

## Behaviour
- A scheduled action = one tool call stored with a time: `ScheduledAction(id, tool, args, at,
  label, repeat)` where `repeat` ∈ {`none`, `daily`, `weekdays`, `weekends`}.
- Allowlist of tools that may be scheduled: `set_light`, `set_climate`, `control_music`,
  `play_music`, `run_scene` (if registered). Never a tool that requires confirmation.
  Unknown/forbidden tool or args that are not a JSON object → `ToolArgumentError` at
  scheduling time.
- Store: `BYTE_ACTIONS_PATH` (default `data/actions.json`), atomic writes, port + JSON + memory
  adapters with a shared contract suite.
- Runner loop: piggy-back on the existing 5 s reminders loop or add `run_actions` in the
  lifespan; due actions run through `ToolRunner.run(ToolCall(...), conversation_id="scheduler",
  segment=None)` so they get the same timeout/shielding/logging. After running: `none` →
  removed; recurring → `at` moved to the next valid occurrence (pure function in domain, DST
  safe with the owner's timezone). An action more than 10 minutes overdue (server was off) is
  skipped and rescheduled/removed, never fired late.
- Optional spoken confirmation: if `BYTE_ACTIONS_ANNOUNCE=true`, put a short reminder
  ("Desliguei a luz da sala, como pedido") in the reminder store; default false.

## Tools (segment `home`)
- `schedule_action(tool, args, at?, in_minutes?, repeat?, label?)` — `args` is a JSON string
  (keeps the schema simple for both OpenAI and Gemini); exactly one of `at` (ISO 8601) or
  `in_minutes`. Result: `"agendado: <label> <dd/mm HH:MM>"`. `label` defaults to a code-made
  summary (`tool.summarize(args)` or tool name + main arg).
- `list_scheduled_actions()` — `"dd/mm HH:MM <label> (todo dia)"; ...` or `nenhuma ação`.
- `cancel_scheduled_action(label)` — fuzzy match like `cancel_reminder`, ambiguity → ask.

## Panel / API
- `GET /api/v1/actions`, `DELETE /api/v1/actions/{id}`; panel lists them under reminders with a
  cancel button.

## Tests
Next-occurrence function (daily, weekdays across Friday→Monday, weekends, DST); contract suite;
tool validation (forbidden tool, bad JSON, both/neither time args, past time); loop: fires due,
skips stale, reschedules recurring, removes one-shot, failing tool does not stop others; routes.
