# Plan 10 — Expenses and money through FinFlow (replaces the Google Sheets adapter)

Owner's call (2026-12-04): forget the spreadsheet. Byte's money features talk to **FinFlow**, the
owner's personal finance app running on the same server (`~/Projetos/FinFlow`, Docker project
`finflow`). FinFlow exposes an **MCP server** (streamable HTTP, `FastMCP("FinFlow")`, path `/mcp`,
`Authorization: Bearer <FINFLOW_MCP_TOKEN>`), container service `mcp` on network
`finflow_default`, port 8001 (host loopback `127.0.0.1:8011`). Read its tools in
`~/Projetos/FinFlow/backend/apps/mcp_server/tools.py` (read only; never edit FinFlow):
`month_summary(year, month)`, `list_transactions(year, month, type?)`,
`add_transaction(type, description, amount, date, category?, payment_method?, is_paid?, key?)`
(idempotent with `key`), `update_transaction(id, amount?, is_paid?, description?)`,
`list_fixed()`, `add_fixed(...)`, `list_categories()`, `list_payment_methods()`,
`card_invoices(year, month)`. Money is a decimal string `"1234.56"`; dates `YYYY-MM-DD`;
category and payment method are NAMES (case-insensitive). Errors come back as tool errors.

## 1. Remove the Sheets adapter
Delete `adapters/google/google_sheets_expenses.py`, its tests, the `BYTE_EXPENSES_*` settings,
`.env.example` lines, `ExpensesError` if nothing else uses it, the `spreadsheets` scope in
`scripts/google_login.py`, and the Sheets section of `docs/jarvis/FEATURES.md`.

## 2. FinFlow adapter (driven side)
- New optional extra `finflow = ["mcp>=1.2"]` in `pyproject.toml`; add it to `dev` too. Regenerate
  `requirements.lock` with the exact command in its header plus `--extra finflow` (uv is at
  `~/.local/bin/uv`). Install into the shared venv (`uv pip install --python
  /home/master/byte/backend/.venv/bin/python mcp`).
- `adapters/finflow/client.py`: tiny `FinFlowClient` wrapping the MCP SDK client
  (`mcp.client.streamable_http.streamablehttp_client` + `ClientSession`): `async call(tool,
  args) -> object` (parsed JSON of the result: structured content or the text block), short
  timeout (`BYTE_FINFLOW_TIMEOUT`, default 8 s), any failure wrapped in a `FinanceError`
  (`DomainError`) keeping `__cause__`. Keep one session open and reconnect on failure, or open
  per call if simpler (measure; per-call is fine if < 300 ms). Exclude only this file from
  coverage if needed (integration).
- `adapters/finflow/finflow_finance.py`: implements the port below on top of a client
  interface (unit-tested with a fake client). Cache `list_categories`/`list_payment_methods`
  for 1 h; an unknown category error lists the valid names so the model can retry.

## 3. Port: extend `ExpensesPort` (rename only if it stays small and clear)
Keep `add_expense`, `list_expenses`, `month_total` (panel uses them) and add:
- `summary(year, month) -> MonthSummary` (income, expense, balance, pending_count, top categories)
- `bills(year, month) -> tuple[Bill, ...]` — unpaid expenses of the month (id, description,
  amount_cents, due date)
- `mark_paid(bill_id) -> None`
- `add_income(key, amount_cents, description, day) -> None`
- `cards(year, month) -> tuple[CardStatus, ...]` (name, invoice amount, due date, limit used %)
Domain dataclasses in `domain/` (cents as int inside Byte; convert at the adapter). The
in-memory adapter implements all of it for tests and for running without FinFlow.

## 4. Tools (segment `finance`, short pt-BR descriptions and results)
- `add_expense` keeps its confirmation; gains optional `payment_method` (name) and passes the
  idempotency key to FinFlow.
- `finance_summary(month?)` — "Dezembro: entrou X, saiu Y, saldo Z; maiores: Mercado X, ...; 2 contas pendentes."
- `pending_bills()` — unpaid bills of this month sorted by due date, "Unimed 380 dia 12; ...".
- `pay_bill(description)` — fuzzy match on unpaid bills (`args.matches`/`same`), ambiguity →
  list; marks paid. Requires confirmation (money).
- `add_income(amount, description, date?)` — requires confirmation.
- `card_status()` — invoices and limit use.
- Prompt: one short sentence for money questions → these tools.

## 5. Briefing + proactive
- Briefing extra section: unpaid bills due today..+3 days: "Contas a vencer: Unimed, 380 reais,
  dia 12." (wire in `deps.get_briefing` extras; spoken amounts in words-friendly form "380 reais").
- No new loop.

## 6. Wiring and network (server = this machine; Tailscale constraint unchanged)
- Settings: `BYTE_FINFLOW_MCP_URL` (unset = in-memory), `BYTE_FINFLOW_MCP_TOKEN` (secret),
  `BYTE_FINFLOW_TIMEOUT`. `deps.get_expenses` picks FinFlow when URL+token are set; if the
  `mcp` extra is missing, log a warning and use in-memory (never fail the boot).
- Compose override `docker-compose.finflow.yml`: joins `api` to the external network
  `finflow_default` and sets `BYTE_FINFLOW_MCP_URL: http://mcp:8001/mcp`. Opt-in through
  `COMPOSE_FILE=docker-compose.yml:docker-compose.finflow.yml` in `.env`, so Byte still boots
  when FinFlow is down or absent. Document in `docs/jarvis/finflow.md`: copy
  `FINFLOW_MCP_TOKEN` from FinFlow's `.env` into Byte's `.env` as `BYTE_FINFLOW_MCP_TOKEN`.

## 7. Verification
Unit tests with a fake client (all tools, adapter conversions, cache, error wrapping, briefing
line, deps selection, missing extra). Then ONE read-only smoke test by hand against the real
server at `http://127.0.0.1:8011/mcp`: a short script that loads the token from
`~/Projetos/FinFlow/.env` itself (never print it) and calls `list_categories` and
`month_summary` for the current month through your client. Never call a write tool
(`add_transaction`, `update_transaction`, `add_fixed`) against the real FinFlow.
