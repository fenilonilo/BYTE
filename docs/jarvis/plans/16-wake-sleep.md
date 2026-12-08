# Plan 16 — Wake-up and bedtime routines (presets on scenes + scheduled actions)

Context: owner's day (`~/Projetos/Organizacao/docs/rotina-design.md`, section 3 "Google Home"):
wake 09:30 → lamp 100%, AC off, announce "Daily em 30 minutos", music loud; 15 min before sleep
→ announce + warm dim light; at sleep time → lamp off. Byte already has scenes (`run_scene`),
recurring scheduled actions (`schedule_action`), the briefing and reminders.

## Behaviour
- New tool `say(text)` (segment `agenda`): puts a reminder due now with that text (spoken by the
  voice device via Piper; phone fallback applies). Add `say` to the scene step allowlist
  (`domain/scenes.SCENE_TOOLS`) and to the scheduled-action allowlist (`domain/actions`), so a
  scene can talk. Also allow `daily_briefing` as a scene step? No: instead a scene step
  `say` with the special text `{briefing}` composes the briefing (keep it explicit and tested).
- Tool `setup_routine(kind, time, days?)` (segment `home`), `kind` = `acordar` | `dormir`:
  - `acordar`: creates/overwrites scene "acordar" = lamp on 100% white, AC off, `say` "Bom dia!
    Daily em 30 minutos." (time-aware text is fine), `say` `{briefing}`, then optional
    `play_music` only if the owner names a playlist later (skip by default); schedules
    `run_scene acordar` at `time` repeating `weekdays` by default.
  - `dormir`: scene "pré-sono" = lamp warm 20%, `say` "Hora de desacelerar: 15 minutos para
    dormir."; scene "dormir" = lamp off, music pause; schedules "pré-sono" at time−15 min and
    "dormir" at time, `daily` by default.
  - Re-running replaces the previous schedule of that kind (find by label). Result lists what
    was created. Use the real `set_light`/`set_climate`/`control_music` argument names.
- Prompt: one sentence: "me acorda às 9:30 nos dias úteis" / "quero dormir à 1h" →
  `setup_routine`.
- Doc: add a "Rotinas acordar/dormir" section to `docs/jarvis/FEATURES.md`.

## Tests
`say` tool; `{briefing}` expansion; scene allowlists; setup creates the scenes and actions,
idempotent re-run, time−15 crossing midnight, days parsing.
