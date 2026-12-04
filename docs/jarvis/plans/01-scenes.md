# Plan 01 — Scenes and home status

Goal: "Byte, boa noite" / "modo cinema" runs several device actions in one tool call, and the
owner can save the current state of the house as a scene by voice. One call replaces many
(saves tokens and latency).

## Behaviour
- Scenes live in a JSON file `BYTE_SCENES_PATH` (default `data/scenes.json`):
  `{"boa noite": [{"tool": "set_light", "args": {...}}, {"tool": "set_climate", "args": {...}},
  {"tool": "control_music", "args": {"action": "pause"}}]}`. Read on every call (owner may edit
  the file without restart); missing file = no scenes. Write atomically (tmp + replace).
- Only steps whose tool exists in the registry and does NOT require confirmation are allowed
  (allowlist: `set_light`, `set_climate`, `control_music`, `play_music`, `queue_music`,
  `show_weather`). Anything else is rejected when saving and skipped (logged) when running.
- Steps run concurrently (different devices) through the same tool objects, each with the tool
  timeout; one failing step never stops the others. Result: `"cena boa noite: 3 ok"` or
  `"cena boa noite: 2 ok, falhou: set_climate"`.
- Scene name matching reuses `application/tools/args.matches` (accent/case-insensitive);
  ambiguous or unknown → `ToolArgumentError` listing the scene names.

## Tools (segment `home`)
- `run_scene(name)` — runs a scene.
- `list_scenes()` — names only, `"; "` joined.
- `save_scene(name)` — snapshot of current lights (power, brightness/colour if on) and climate
  (power, mode, target temperature) via the ports, written as steps. Overwrites same name.
- `delete_scene(name)` — requires confirmation (destructive).
- `home_status()` — one compact line with every light, climate and music state, read
  concurrently; an unreachable device appears as `indisponível`.

## Shape
- `domain/scenes.py`: `SceneStep(tool: str, args: Mapping[str, object])`, `Scene(name, steps)`
  frozen dataclasses + pure validation helper.
- `ports/scenes.py`: `ScenesPort` (`all()`, `put(scene)`, `remove(name)`).
- `adapters/files/json_scenes.py` and `adapters/memory/in_memory_scenes.py`; one contract suite
  run against both.
- `application/tools/scenes.py`: the tools. `RunScene` needs the registry's tools: build it in
  `catalog.build_tool_registry` after the device tools, passing a lookup over them.
- Prompt (`application/prompts.py`): one short sentence: for scenes/"modo X"/"boa noite" call
  `run_scene`; for "como está a casa" call `home_status`.

## Panel / API
- `GET /api/v1/scenes` → `{"scenes": ["boa noite", ...]}`; `POST /api/v1/scenes/{name}/run`
  → `{"result": "..."}` through `ToolRunner` (same as other control routes in `api/control.py`).
- Panel: a row of scene buttons in the home section (vanilla JS, same style as existing
  buttons). Hide the row when there are no scenes.

## Tests
Domain validation; JSON + memory contract suite (round trip, atomic write, missing file);
`run_scene` concurrency + partial failure + unknown tool skipped; `save_scene` snapshot with
in-memory light/climate; `home_status` with one failing device; routes; panel test if logic is
non-trivial.
