# Plan 03 — Daily briefing ("Bom dia, Byte")

Goal: like OpenJarvis' `morning_digest`, but with zero model calls: at a configured time Byte
speaks a short briefing of the day; on request ("bom dia", "como está meu dia") the model calls
one tool that returns the same text.

## Content (pure code, pt-BR, short sentences Piper reads well; skip any empty or failing part)
1. Greeting by hour: "Bom dia" / "Boa tarde" / "Boa noite", plus `BYTE_OWNER_NAME` if set.
   Weekday and date in words ("quinta-feira, 4 de dezembro").
2. Weather at home (`BYTE_WEATHER_HOME`, existing `WeatherPort`): now, min/max today, and rain
   warning if today's rain chance >= 50% (with the hour if the forecast gives it).
3. Today's calendar events (`CalendarPort.list_events(today)`): count + first 5 "título às H e M"
   (reuse `domain.reminders.spoken_time`).
4. Today's pending reminders/alarms from `ReminderStorePort` (not calendar warnings).
5. Notion tasks for today if Notion is configured (`RoutineSourcePort`, same call
   `routine_tasks` uses), first 5 titles.
6. Optional extra sections are passed as async callables returning `str | None`, so later plans
   (Google Tasks lists, expenses) plug in without touching this code.
Each section is read concurrently with its own short timeout (`asyncio.wait_for`, ~5 s);
total text capped (~700 chars).

## Shape
- `application/briefing.py`: `Briefing` class: `__init__(weather, home, calendar, reminders,
  notion | None, clock, extra: Sequence[Callable[[], Awaitable[str | None]]] = ())`,
  `async def compose() -> str`. Pure formatting helpers in `domain/briefing.py` (tested
  directly).
- Tool `daily_briefing()` (segment `agenda`) returns `compose()`. Prompt: one sentence: for
  "bom dia"/"como está meu dia" call `daily_briefing` and read it as is.
- Scheduled delivery reuses the reminder pipeline (Piper + `/ws/notifications` + ack + waits for
  reconnect): `BYTE_BRIEFING_TIME` (`HH:MM`, empty = off, default empty) and
  `BYTE_BRIEFING_DAYS` (default `0,1,2,3,4,5,6`, Monday=0). A small loop (`run_briefing`, in the
  lifespan, checks every 30 s with the wall clock) composes the text when the time is reached
  and puts a `Reminder(id=f"brief-{date}", kind=lembrete, at=now, expires_at=now+2h)` into the
  reminder store once per day (the id makes it idempotent across restarts). Make sure
  `list_reminders`/`cancel_reminder` and the panel do not show `brief-` ids as owner reminders
  (treat like calendar warnings).
- `GET /api/v1/briefing` → `{"text": "..."}` for the panel/Android; panel: a "Briefing" button
  that shows the text in the existing reply/toast area.

## Tests
Formatting helpers (greeting by hour, date words, rain line, caps); `compose` with in-memory
adapters including a section that raises and one that times out (use a fake that never returns
+ small timeout); the loop fires once per day, respects days, survives restart (id exists →
no duplicate); route.
