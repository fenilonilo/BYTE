# Plan 13 — Weekly report (Sunday, before the owner's 16:00 planning)

## Behaviour (no model)
- `BYTE_WEEKLY_REPORT` like `6@15:45` (weekday@HH:MM, Sunday = 6; empty = off). Lifespan loop
  (30 s poll, once per week, id `week-YYYY-WW`, not owned) composes and puts a spoken reminder;
  the hub's phone fallback covers the owner being away.
- Content (each part optional, concurrent, 5 s timeout each, like `Briefing`):
  1. Notion tasks Monday..Sunday of this week (`RoutineSourcePort.tasks`): per `Tipo`, counts of
     Feita / Mínima / Furou / still Planejada; current streak of days with every task Feita or
     Mínima.
  2. Running sessions done this week (Tipo Corrida with Feita/Mínima).
  3. Money this week (`ExpensesPort.list_expenses` of the month(s) covering the last 7 days):
     total spent and the top 2 categories; month balance from `summary` if available.
  4. Next week: the first 3 tasks of Monday.
  Spoken pt-BR, ~600 chars cap, cut at a sentence.
- Tool `weekly_report()` (segment `agenda`) returns the same text on demand
  ("como foi minha semana?"). `GET /api/v1/weekly-report` → `{"text"}`.

## Shape
`application/weekly_report.py` (composer + loop, reuse `briefing.py` helpers `cap`, guarded
sections), pure counting/formatting in `domain/weekly.py`.

## Tests
Counting and streak on fixtures; composer with a failing and a timing-out section; loop once per
week; route; tool.
