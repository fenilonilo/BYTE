# Spec 16: parcels

Approved by the owner on 2026-12-22 (stage 4 of four). Builds on Spec 14.

## Goal

Every order in one list, and Byte speaks when something changes.

## Sources

Each is an adapter behind one port; each is absent until configured, and one that is down stops only
itself.

| Source | Needs | Gives |
|---|---|---|
| Code, by hand | nothing (without a tracker it is only listed) | an entry the owner typed or said |
| PacoteVício | the owner's free API key | carrier, status and events for a code |
| Public link | nothing | the page's text, read again from time to time |
| Gmail | a separate Google login with read-only mail | Amazon, Mercado Livre and Magalu order e-mails |
| Phone notifications | the app and an Android permission | the three stores' notices, the fastest source |

## Rules

- **Statuses**: `pedido`, `enviado`, `em_transito`, `saiu_para_entrega`, `entregue`, `problema`,
  `desconhecido`. A parcel never goes back, except to `problema`.
- **One parcel, many sources**: joined by tracking code, else by store and order number.
- **Byte speaks** once for each of: out for delivery, delivered, problem, past the promised day, 7 days
  without news. Spoken through the notice gate as scheduled notices.
- **Gmail**: its own refresh token, so losing it never breaks Calendar and Tasks. Only messages whose
  authenticated sender is one of the three stores are opened. The body is parsed in memory and
  dropped; only order number, product, status and date are kept. The model never sees an e-mail.
- **The e-mail parsers are not proven.** No real message was available while writing them. They are
  marked so in the code, a message they cannot read is counted and skipped, never guessed, and the
  owner is asked for two or three real ones per store.
- **Links**: https only, on port 443. The address is resolved first and refused when private,
  loopback, link-local, carrier-grade NAT (100.64.0.0/10, the tailnet) or otherwise not global; the
  connection goes to the address that was checked; every redirect is checked again, at most 3. No
  cookies, 10 s, 1 MB. The model is called only when the page's text changed, sees at most 4,000
  characters, has no tools, and must answer with one of the statuses. Pages behind a login do not
  work, and Byte says so.
- **PacoteVício** receives the codes. Its free plan asks for a link to their site wherever the data is
  shown: `GET /parcels` returns it as `attribution` for the screens.
- Delivered parcels leave the list after 14 days and the file after 60.
- Logs: parcel id, source, status. Never product, code or text.

## Not known yet

The Mercado Livre API may let a buyer list their orders; its documentation refused access. If it
does, it replaces the e-mail for that store.
