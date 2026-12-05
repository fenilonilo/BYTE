# Plan 19 — Panel visuals for round 2 (money, health, today icons, home summary)

The round-2 features talk by voice, but the panel shows little of them. Panel = `frontend/`
(vanilla JS, `h()` builder, SVG `ICON` map, `api.js` mock mode `?mock=1`). Keep the look.

## API (control router, `docs/web-api-contract.md`)
- `GET /finance/summary?year&month` → `{income_cents, expense_cents, balance_cents,
  pending_count, top:[{category, cents}]}` (ExpensesPort.summary).
- `GET /finance/bills?year&month` → `{bills:[{id, description, amount_cents, due}]}`.
- `POST /finance/bills/{id}/pay` → goes through the same confirmation flow as
  `POST /finance/expenses` (returns `pending_confirmation`; `/confirm` executes) — reuse the
  `pay_bill` tool path or a twin that takes the bill id (validate the id is one of this month's
  unpaid bills; never pay an arbitrary id).
- `GET /finance/cards?year&month` → `{cards:[{name, invoice_cents, due, used_pct}]}`.
- `GET /health-exams/alerts` → `{items:[{name, value, unit, ref_min, ref_max, day, flag}]}`
  (HealthPort.summary filtered out-of-range; 404 when Saúde is not configured, 502 unavailable).
  Health values are shown only to the token holder; never logged.
- Each route: integration off → 404 (section hidden); failing → 502 (section shows its
  unavailable state).

## Panel
- Finanças section (Aplicativos view): month summary strip (entrou/saiu/saldo, top 3),
  "Contas a pagar" list sorted by due date with a "Pagar" button (confirmation through the
  existing pending-confirmation UI), and "Cartões" (fatura, vencimento, % do limite bar with
  text). Existing expense list/add stays.
- New "Saúde" section (Aplicativos view, after Finanças): exams out of range, each with value,
  reference and date; empty state "Nenhum exame fora da referência."; hidden on 404.
- Hoje: replace the emoji icons of the timeline (they render as empty boxes without an emoji
  font) with SVG icons from/added to the `ICON` map; add a "Semana" button that shows
  `GET /weekly-report` text in the same note area as the day cards.
- Início "Atividades" panel: add a "Hoje" line ("próximo: 19:00 Go: Dia 7") and a "Contas"
  line ("2 a pagar esta semana") from data the sections already load.
- Mock data for every new route in `api.js`.

## Tests
Route tests with in-memory adapters (summary, bills, pay → pending → confirm marks paid, id
not in unpaid list → 422/404, cards, health alerts on/off/failing). JS `node --check`; pure
helper tests if you add helpers.
