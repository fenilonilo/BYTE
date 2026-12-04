# Plan 12 — Today's study/training card, block alerts, editable plans

Context: the owner follows day-by-day plans kept as Markdown in `~/Projetos/Organizacao`:
- Go: `golang/PLANO-DIA-A-DIA.md`, one card per day: heading `### 📅 Dia NN — Seg 30/11 · fizzbuzz`
  followed by the card body (videos, reading §, exercise, test command).
- Running: `projetos-claude/corrida/conhecimento/plano-corrida.md`: sessions Mon/Wed/Fri 18:00,
  "## 📅 As 12 semanas" table (C1..C12 from 30/11/2026), holidays without running, minimum day.
Read both files and `docs/rotina-design.md` first.

## Behaviour
- Setting `BYTE_PLANS_DIR` (default empty = off) pointing at the Organizacao folder; inside
  Docker it is mounted by a compose override `docker-compose.organizacao.yml`
  (`${BYTE_ORGANIZACAO_HOST:-~/Projetos/Organizacao}:/organizacao` read-write) with
  `BYTE_PLANS_DIR=/organizacao`. Missing dir → tools absent, boot unaffected.
- Pure parsers in `domain/plans.py` (unit-tested against copies of the real headings):
  - `go_card(text, day) -> Card | None` — the card whose heading date is `day` (dd/mm); title
    (after "·") and body; a day without a card (weekend/holiday) → None.
  - `run_session(text, day) -> Card | None` — week number from the start date, the table row for
    that week, only on Mon/Wed/Fri, None on holidays/weekends.
- Port `PlansPort` (read text, write text with a timestamped `.bak` copy next to the file) +
  file adapter + in-memory adapter.
- Tools (segment `agenda`):
  - `today_card(front, day?)` — `front` = `go` or `corrida`; returns a short spoken summary
    (title, exercise or session, minimum version), capped ~400 chars.
  - `update_card(front, day, new_text)` — replaces that day's card body (Go) or that week's row
    (corrida); requires confirmation (edits the owner's files); keeps the `.bak`.
- Block alerts (no model): `BYTE_BLOCK_ALERTS` like `go@18:55@0-4,corrida@17:55@0,2,4`
  (front@HH:MM@weekdays). A lifespan loop (30 s poll, once per alert per day, ids
  `block-<front>-YYYY-MM-DD`, not owned) puts a spoken reminder at that time: "Go em 5 minutos:
  dia 7, contapalavras." / "Corrida em 5 minutos: semana 2, ...". If a scene named
  `estudo` (Go) or `corrida` exists, also run it through the tool registry
  (`run_scene`), ignoring errors. No card that day → no alert.
- Prompt: one sentence: "o que é o Go/treino de hoje" → `today_card`.

## Tests
Parsers on fixtures copied from the real files (several dates, weekend, holiday, last week),
alert config parsing, loop (once per day, weekday filter, scene optional), update with `.bak`,
tools.
