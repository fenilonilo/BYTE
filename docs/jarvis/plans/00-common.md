# Common rules for every Byte JARVIS plan

- Work only inside your git worktree. Python lives in `backend/`. Use the shared venv:
  `source /home/master/byte/backend/.venv/bin/activate`, then from your worktree's `backend/`
  run `PYTHONPATH=. ruff check . && ruff format . && PYTHONPATH=. pyright && PYTHONPATH=. pytest -q`.
  All three must be green (coverage >= 80%). Panel tests: `node --test frontend/tests/*.test.mjs`.
- Follow the existing shape: `domain/` pure dataclasses, ports as `ABC`, adapters behind ports,
  tools under `application/tools/`, registration in `application/tools/catalog.py` + `api/deps.py`,
  settings in `config.py` (`BYTE_` prefix) and `.env.example` (empty values). Read
  `CLAUDE.md` for the codebase layout; the owner has relaxed its scope rules (2026-12-04): if a
  plan item conflicts with an old rule, the plan wins.
- Hard constraint: Byte runs on the home server and must stay reachable over Tailscale. Never
  break `docker-compose.yml`, Caddy, the panel or the Android app's API contract (add, do not
  rename or remove response fields).
- Save model tokens: deterministic code over model calls; short tool descriptions (pt-BR) and
  short tool results. Never log secrets, tool arguments or message content.
- Every vendor call has a short timeout; a failing integration never breaks boot or another feature.
- TDD: write the tests with the code. In-memory adapters for unit tests; never hit a real vendor.
- Do NOT edit `CLAUDE.md` (the reviewer updates it). Do update `docs/web-api-contract.md` when you
  add routes, and `.env.example` when you add settings.
- Commit on your worktree branch with Conventional Commits when green. Final report: files
  changed, new settings, routes, tools, test results, anything left undone.
