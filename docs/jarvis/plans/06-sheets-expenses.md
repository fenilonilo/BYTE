# Plan 06 — Real expenses on Google Sheets

Goal: `add_expense` / `month_total` stop being in-memory (lost on restart) and write to the
owner's Google spreadsheet, which stays editable from the phone.

## Behaviour
- Configurable layout, because the owner's sheet already exists:
  `BYTE_EXPENSES_SHEET_ID` (spreadsheet id; unset = in-memory as today),
  `BYTE_EXPENSES_TAB` (default `Gastos`; may contain `{month:02d}` and `{year}` placeholders
  for one tab per month), `BYTE_EXPENSES_COLUMNS` (default `data,descricao,categoria,valor`:
  the order of columns A..; unknown names are left blank).
- Append: `POST https://sheets.googleapis.com/v4/spreadsheets/{id}/values/{tab}!A:Z:append?
  valueInputOption=USER_ENTERED` with one row; date written `dd/mm/yyyy`; amount written as
  a number in reais (`12.50` → `12,5`? use USER_ENTERED with a plain decimal string `12.50`
  and document it); the domain keeps cents as int.
- Read month: `GET .../values/{tab}!A:Z`, parse rows (skip header/blank/unparseable rows,
  accept `dd/mm/yyyy` and ISO dates, `R$ 1.234,56` and `1234.56` amounts), filter by
  month. Pure parsing functions in the adapter module, unit-tested.
- Idempotency: `add_expense` already confirms; the idempotency `key` must not add the same row
  twice within the process (remember the last N keys).
- Short timeouts; errors wrapped in a `DomainError` subclass (`ExpensesUnavailableError` or the
  existing equivalent); never log amounts or descriptions.

## Shape
- `adapters/google/google_sheets_expenses.py` implementing `ExpensesPort`; share the OAuth
  token refresh with the calendar adapter (extract a tiny `google/oauth.py` helper only if it
  removes real duplication).
- `scripts/google_login.py`: add scope `https://www.googleapis.com/auth/spreadsheets` (owner
  re-runs login once; note it in `.env.example` and the report).
- `api/deps.get_expenses`: Google adapter when `BYTE_EXPENSES_SHEET_ID` and Google credentials
  exist; in-memory otherwise.
- Run the existing expenses port contract suite against the new adapter with an HTTP fake
  (same technique as the calendar adapter tests).

## Tests
Row parsing (dates, BR money formats, garbage rows); tab placeholder rendering; request
shapes; error wrapping; idempotency; deps selection.
