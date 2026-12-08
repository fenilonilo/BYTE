# Plan 09 — Local fast path for short commands (zero tokens)

Goal: obvious short chat commands ("apaga a luz", "liga o ar", "pausa a música", "próxima",
"volume 30", "boa noite" scene, "bom dia" briefing) run without calling the model: faster and
free. Owner override (2026-12-04): hand-written intent matching is allowed here.

## Behaviour
- Pure matcher `domain/fast_path.py`: `match(text, scene_names) -> FastCommand | None`.
  Normalise (lowercase, strip accents and punctuation, drop a leading wake name: "byte", "bite",
  "baite", "vai", "baixa"). Only utterances of at most 6 words that match a whole pattern; any
  extra content (time, condition, question, "e", "depois", "em", "às", numbers other than the
  volume) → `None` (fall back to the model). Never guess.
- Patterns (pt-BR):
  - lights: `(apaga|apague|desliga|desligue) (a )?luz` → `set_light {"power": "off"}`;
    `(acende|acenda|liga|ligue) (a )?luz` → `set_light {"power": "on"}`.
  - climate: `(liga|ligue) o ar( condicionado)?` / `(desliga|desligue) o ar...` → `set_climate`.
  - music: `pausa|pause|para a musica|pausa a musica` → `control_music pause`; `continua|
    volta a musica|play` → resume; `proxima( musica)?` → next; `volume N` (0..100) → volume.
  - scenes: an utterance equal to a scene name, or `modo <scene>`, or `ativa (a cena )?<scene>`.
  - briefing: `bom dia` alone → `daily_briefing` (only if registered).
  Check the real argument names/enums of `set_light`, `set_climate`, `control_music` in
  `application/tools/` and build args exactly as those tools expect.
- `ProcessChatMessage`: before calling the model, if there is no pending confirmation for the
  conversation and the fast path matches a registered tool allowed in the request's segment,
  run it through `ToolRunner.run` and reply with a short code-made sentence from the tool
  result (e.g. "Pronto, luz apagada." / "Não consegui: <erro>"). Store the user message and
  the reply in the conversation like a normal turn so the model has context later.
- `BYTE_FAST_PATH` (default true) to turn it off. Log `chat.fast_path` with the tool name only.
- Live voice is unchanged (audio goes straight to the provider).

## Tests
Matcher table test with many positives and negatives (time/condition/question/extra words must
NOT match); accents and wake-name stripping; scene names; chat use case: fast path skips the
model (ScriptedChatModel with no script must not be called), pending confirmation disables it,
unknown/unregistered tool falls back to the model, setting off falls back.
