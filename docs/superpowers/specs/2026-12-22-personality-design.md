# Spec 15: personality and small joys

Approved by the owner on 2026-12-22 (stage 3 of four). Builds on Spec 14.

## Design

1. **Persona file.** `data/persona.md`, written by the owner: tone, humor, catchphrases, opinions.
   At most 600 characters reach the prompt, read again when the file changes. Missing file: the
   prompt stays as it is today. The safety rules of the prompt come after it and win.
2. **Phrases that vary.** Four to six versions of each fixed line (fast path replies, greeting,
   held notices, "nothing new"), chosen by code, never the same twice in a row.
3. **Mood.** `animado`, `normal`, `sonolento`, `preocupado`, `orgulhoso`: a pure function of the hour,
   the study streak and the server's state. Worried wins over everything, then proud, sleepy,
   lively. It shows; it never changes what Byte does or says.
4. **Focus mode.** "Foco por 25 minutos": the scene "foco" if there is one, notices held, a countdown
   for the panel, the app and the body, one short line at the end.
5. **Diary.** The owner talks; the model calls one tool with the text, a one-line summary and any
   tasks it heard. Text on the server only, in files the owner can read and delete. The weekly
   report uses the summaries. Tasks go to the to-do list only when the owner says yes.
6. **One voice (off by default).** Reminders in the live conversation's voice through Gemini TTS, with
   a disk cache; any failure or 4 s of delay falls back to Piper. A script renders samples so the
   owner can hear before switching it on.
7. **Voice message.** The app or panel posts up to 30 s of audio and the house speaker plays it.
8. **Find my phone.** "Cadê meu celular?" sends an urgent push the app turns into a ring.
9. **Attention.** The body and the panel show when Lynus or Claude Code finished or failed.
10. **Body.** Faces for focus and mood, and the attention mark.

## Status for screens

One route, `GET /status`, gives mood, focus and attention; the same object is pushed on
`/ws/notifications` and `/ws/panel` as `{"type":"status", ...}` when it changes.

## Rules

The persona, the diary and voice messages are never logged. Nothing here may delay an alarm. No new
model call except the TTS, which stays off until the owner turns it on.
