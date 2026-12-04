# Plan 15 — Health exams from the owner's "Saúde" app

Context: `~/Projetos/Saude` (read README.md and `saude/app.py`; never edit it) runs on this
server as container `saude` (network `saude_default`, port 8100, host `127.0.0.1:8100`). HTTP
Basic auth with password `SAUDE_SENHA` (any username). Routes: `GET /api/resumo`,
`GET /api/analitos`, `GET /api/analitos/{slug}`, `GET /api/documentos`. Read their JSON shapes
in the code.

## Behaviour
- Port `HealthPort`: `summary() -> tuple[ExamResult, ...]` (latest result per analyte with value,
  unit, reference range, flag out-of-range, date), `exam(name) -> ExamHistory` (latest + previous
  values and dates, trend up/down/stable). Adapter over aiohttp, 5 s timeout, errors wrapped in
  a `DomainError`. In-memory adapter for tests.
- Analyte name matching: accent/case-insensitive over names and slugs (`args.matches`/`same`),
  common synonyms map in domain ("colesterol" → total cholesterol, "glicose", "ldl", "hdl",
  "triglicerídeos", "vitamina d", "tsh") — check the real analyte names via the smoke test.
- Tools (segment `health`, new): `health_exam(name)` — "Colesterol total: 210 mg/dL em
  03/11/2026, acima da referência (até 190); antes 225 em maio: caindo." ;
  `health_alerts()` — latest results out of range, at most 6.
- Settings: `BYTE_SAUDE_URL` (unset = tools absent), `BYTE_SAUDE_PASSWORD` (secret). Compose
  override `docker-compose.saude.yml` joining `api` to external network `saude_default` with
  `BYTE_SAUDE_URL: http://saude:8100` (check the compose service name in
  `~/Projetos/Saude/docker-compose.server.yml`). Doc `docs/jarvis/saude.md` (owner copies
  `SAUDE_SENHA` into Byte's `.env` as `BYTE_SAUDE_PASSWORD`).
- Never log values or exam names (health data).

## Verification
Unit tests with an HTTP fake built from the real response shapes. One read-only smoke test
against `http://127.0.0.1:8100` with the password read from `~/Projetos/Saude/.env` inside the
script, never printed: list analyte names count and one `health_exam` result shape (do not paste
health values into your report beyond "ok").
