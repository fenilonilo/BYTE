# Spec 14: a proactive Byte

Approved by the owner on 2026-12-22 (stage 2 of four). Builds on Spec 3 (reminders) and Spec 13.

## Goal

Byte speaks at the right moment, for a reason the owner recognises, and almost always without
calling a model.

## Notice classes

Every spontaneous word already goes through `ReminderHub`. Each reminder has a class, from its id:

| Class | Which | Rule |
|---|---|---|
| owner | alarms, reminders the owner made, calendar warnings (`cal-`), `say-` | always delivered, as today |
| scheduled | briefing, nudge, block alerts, weekly report, action notices, Muse | held in quiet time and during a conversation |
| spontaneous | new prefix `auto-` | as scheduled, and at most 3 a day |

## The gate

One pure function decides the route of each due notice, before the speaker **and** the phone
branches of `ReminderHub.tick`:

- **deliver**: today's behavior (speaker, then the phone after 60 s with nobody listening);
- **hold**: quiet hours (`BYTE_QUIET_HOURS="HH:MM-HH:MM"`, empty by default: the logs show the owner
  using Byte between 2 and 5 am), "fica quieto hoje" (until 05:00 of the next day), or an open
  conversation. A held notice goes neither to the speaker nor to the phone;
- **phone**: the owner is away. The speaker is skipped and the phone gets it at once.

Held notices released together are spoken as one. A held notice that expires is not lost: it joins
the *missed* list, which "algo que eu deva saber?" reads.

## Presence

The app sends only `home` or `away` (`POST /presence`). The server keeps the last state and its
time, never a position or a history. No report yet means home. A report older than 24 h also
means home.

## Questions with an answer

A reminder may `ask`. The voice service plays it and then listens for 6 s **locally**: only if the
owner speaks does it open a conversation. While a question is pending (15 min) one line tells the
model what was asked, and one tool, `answer_question`, applies the answer in code.

## Habits

Only what the owner asked for (chat, voice, panel), only lights, air and music, only the action and
the time, kept 14 days. Same action within 20 minutes of the same time on 4 of the last 7 days, and
nothing already scheduled near it, gives one offer. "Sim" schedules it; "não" silences that habit
for 30 days.

## Holidays

National ones from BrasilAPI, cached per year; local ones taught by voice. On the eve, at 20:00, if
a "dias úteis" action is due the next day, Byte asks whether to skip it. No answer means it runs.
Briefing and Hoje show the holiday. Study and run alerts stay silent on a holiday.

## Triggers

| Trigger | When | What |
|---|---|---|
| End of a study block | a Notion study task ended 5 to 30 min ago and is still Planejada | asks "Terminou …?" |
| Run weather | 60 min before the run alert, on a run day | speaks only for rain ≥ 50% or UV ≥ 8 |
| Bill due today | 18:00, still unpaid | speaks |
| Left with the air on | `home` becomes `away` | phone only, no daily limit |
| Arrived home | `away` becomes `home` | runs the scene "chegada" if there is one |

"Menos disso" silences the kind Byte used last for 30 days.

## On demand

- "Algo que eu deva saber?": missed and held notices, bills due in 3 days, the next holiday, rain
  today, what is broken. Composed by code.
- "Atrasei uma hora, remaneja": moves today's remaining Planejada tasks in Notion, after a
  confirmation.

## Rules

- A source that is down silences only its own trigger. Every trigger has a test with a fake clock.
- No new model call. Prompts grow by one line, only while a question is pending.
- Logs carry the notice id, class and route, never the text.

## Rulings (2026-12-22, before building)

These win over the plan where they differ.

- **Route order:** owner class: deliver. Quiet or talking: hold. Over the daily limit: hold. Away:
  phone. Otherwise: deliver. When the route is phone but there is no phone, or the notice must not
  go to one (`phone_fallback` false), it is held: nothing is spoken to an empty house.
- **The day turns at 05:00**, for "fica quieto hoje" and for the 3-a-day count alike.
- **Notices held by "fica quieto hoje" are not spoken when it ends.** They go to the missed list.
  Those held by a conversation or by the configured quiet hours are spoken, as one.
- **Owner reminders while away** are spoken at home as today and also copied to the phone once:
  the speaker's ack removes the reminder, and nobody was there to hear it.
- **A question is never folded into a merged notice.** It goes alone, after it.
- **With the owner filter on there is no answer window**, because the filter only judges "Ei Byte".
  The question stays pending and "Ei Byte, sim" answers it.
- **An answer window never saves a wake clip:** it holds no "Ei Byte" and would spoil the training.
- **"Left with the air on" goes straight to the phone** through `PushPort`, not through the store,
  so neither the limit nor the quiet hold applies to it.

## Out of scope

INMET weather warnings (the service refused connections from the server), commute time, the
panel and app switches (notebook, see `docs/handoff-notebook.md`).
