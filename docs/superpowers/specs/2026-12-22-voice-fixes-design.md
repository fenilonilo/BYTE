# Spec 13: voice fixes before the body

Approved by the owner on 2026-12-22. Stage 1 of four (14 proactivity, 15 personality, 16 parcels).

## Why

Measured on the server's voice service, 2026-11-19 to 2026-12-22 (116 sessions, 113 clips):

- 29 sessions opened and nobody talked to Byte. Their wake peak was under 0.87 in 17 cases; among
  sessions with a real conversation it was under 0.87 only once in 76 clips.
- The "nobody spoke, close after 6 s" guard never fired. It compares the microphone level with a
  fixed RMS of 300, and the room's own noise was above 300 in every clip. Each false wake streamed
  about 30 s of the house to the provider.
- After Byte answers, the client closes the session 8 s later unless a transcript arrives, and the
  Gemini mapper holds the transcript until the answer starts. So thinking, speaking and the model's
  latency all share those 8 s, and a long sentence is cut. 16 of 77 sessions closed this way were
  followed by a new wake within 45 s.
- The server has the same flaw at 30 s: transcription pieces after the first do not count as
  activity.
- What the owner says during the wake chime, or in the 0.3 s after Byte stops, is thrown away.

Silero VAD (already installed with openWakeWord) on the same clips, at 0.5: it heard speech in
100% of the wake phrases, never scored the wake chime above 0.16, and was already back to 0.2
(median) on the frame that fires the wake.

## Goal

At most 2 false conversations a week, at most 3% of the owner's calls lost, no sentence cut.

## Design

1. **Local VAD decides what is speech.** It replaces the RMS level. Speech is `speech_frames` (3)
   frames in a row at or above `speech_threshold` (0.7: on the recorded audio it hears 99% of the wake
   phrases and all free speech, and takes half as many TV rooms for speech as 0.5).
2. **Speech holds the session open.** While the owner talks the 8 s clock does not run, for up to
   90 s without any server message (a TV must not hold a session for ever).
3. **Nothing leaves the house before someone speaks.** After a wake, frames are held locally (the
   chime and what is said over it included) and sent from the start of the first speech. Silence
   closes the session after 6 s with nothing sent. One-word commands often fail rule 1, so a softer
   rule (2 frames at 0.5) also starts the sending, counts a recorded command as heard and, on its
   first hit only, restarts those 6 s (never counted from before the session is live); it does nothing else.
4. **The echo tail is not lost.** Frames of the 0.3 s after playback are held; when the owner is
   still speaking right after it, they are sent too.
5. **A wake needs a peak of 0.87** (`BYTE_VOICE_MIN_PEAK`) to open a conversation. Stopping an
   alarm and cutting Byte off keep the old rule: neither opens a session.
6. **The server hears activity too.** Every transcription piece, and a `{"type":"speaking"}` message
   from the client, count as activity, for up to 120 s per user turn.
7. **`audio_stream_end`.** When the client's audio pauses for more than 1 s the provider is told,
   as Google's Live guide asks. A new `LiveSession.pause_audio()`; a no-op on OpenAI.
8. **Recordings.** Wakes, near misses and commands, in separate folders, 500 each, on the server
   only, folders 0700 and files 0600.
9. **Labelling page.** A host-side tool bound to loopback: play a clip, press "era eu", "não era" or
   "descartar". The owner reaches it with `tailscale serve` while labelling.
10. **Owner filter, off by default.** A small classifier trained on the labelled clips says whether
    the wake phrase came from the owner. It is a separate gate: openWakeWord's own verifier replaces
    the wake score, which would break rule 5. Toggled by voice, panel or app; the voice service
    stores the choice. It never applies to stopping an alarm.
11. **Training pack.** One command builds a zip with the labelled clips, October's recordings, a
    test set split by day, and the steps for the notebook. Training itself runs on the notebook.
12. **Firmware.** The same clock and hold-until-speech rules in `firmware/main/live.c`, with speech
    judged against the measured noise floor.

## Compatibility

Old voice service with new API and the reverse both work: unknown message types are ignored on both
sides, and no existing message changes.

## Not in this stage

Echo cancellation, plain talk-over, running the wake model on the ESP32, the panel's wake rule and
the trainer (notebook-owned: see `docs/handoff-notebook.md`), switching to `gemini-live-1` (one
setting, after these fixes are measured).

## Rulings

- The approved plan said "also send the 0.5 s before the wake". Dropped: it holds the end of
  "Ei Byte", and the model could answer it on every false wake. Rule 3 covers the need.
- The panel is full duplex and never pauses, so rule 7 never fires there.
