# Phone notifications (ntfy, self-hosted, tailnet only)

Reminders, alarms and the daily briefing that the voice device did not acknowledge within
`BYTE_PUSH_AFTER_SECONDS` (default 60) reach the phone. So do Lynus' "task finished or failed"
and anything the owner tells Byte to send ("me manda isso no celular", tool `notify_phone`).
A reminder leaves the store once the phone push succeeded; if the push fails it stays and the
device still says it on reconnect.

The `ntfy` service in `docker-compose.yml` listens on host loopback only
(`127.0.0.1:2586`) and denies everything by default. Only the tailnet reaches it.

## Setup (once)

1. Start it: `docker compose up -d ntfy`.
2. Create the user and a token:

   ```
   docker compose exec ntfy ntfy user add --role=admin byte
   docker compose exec ntfy ntfy token add byte
   ```

3. Put the token in the root `.env` as `BYTE_NTFY_TOKEN=tk_...`. Compose then sets
   `BYTE_NTFY_URL=http://ntfy:80/byte` for the API (topic `byte`). Without the token, push is off.
4. Expose it on the tailnet only, over HTTPS:

   ```
   tailscale serve --bg --https=8443 http://127.0.0.1:2586
   ```

   Set `BYTE_NTFY_BASE_URL=https://<host>.ts.net:8443` in `.env`, then
   `docker compose up -d ntfy api`. Never use `tailscale funnel`: that is the public internet.
5. On the phone (Tailscale connected), install the ntfy Android app, add the server
   `https://<host>.ts.net:8443` with user `byte` (or the token), and subscribe to topic `byte`.
   Allow it to bypass battery optimisation so urgent alarms arrive.

## Priorities

Alarms go as `urgent`; reminders, calendar warnings, the briefing and Lynus as `default`.
