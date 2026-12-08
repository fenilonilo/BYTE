# Plan 17 — Server status and alerts

Byte runs in Docker on the owner's home server. Do NOT mount the Docker socket into Byte (it is
root on the host). Instead a host-side user timer writes a status snapshot that Byte reads.

## Host side (`deploy/host-status/`)
- `host-status.sh` (bash, `set -Eeuo pipefail`, no secrets): writes atomically
  `$OUT/status.json` with: `time` (ISO), `uptime_s`, `load` (1/5/15), `mem` {total, available},
  `disks` [{mount, size, used, pct}] for `/` and `/srv/drive` (if mounted), `containers`
  [{name, state, health}] from `docker ps -a --format '{{json .}}'`, `backup`
  {last_dir_time, last_result} from the newest dir in `/srv/drive/backups` and
  `systemctl --user show server-backup.service -p Result -p ExecMainExitTimestamp`,
  `tailscale` {online} from `tailscale status --json` if available. Missing tools → field null.
- `install-host-status.sh`: user systemd service + timer every 2 min (like
  `~/server-setup/install-backup.sh`, read it), `OUT=~/byte/host-status` (mode 755 dir, file
  644). Do not run the installer; the owner does.
- Compose override `docker-compose.host.yml`: mount `~/byte/host-status:/app/host-status:ro`
  and set `BYTE_HOST_STATUS_PATH=/app/host-status/status.json`.

## Byte side
- Port `HostStatusPort.read() -> HostStatus` + file adapter (stale if `time` older than 10 min →
  status says so) + in-memory adapter. Domain `HostStatus` dataclasses + pure `problems(status,
  now) -> tuple[str, ...]`: container exited/unhealthy/restarting, disk ≥ 90%, available memory
  < 5%, backup older than 26 h or last result not `success`, snapshot stale, tailscale offline.
- Tool `server_status()` (segment `home`): one line: "Servidor ok: 12 containers rodando, disco
  41%, memória 63%, backup de hoje 03:30." or the problems.
- Alerts (no model): lifespan loop every 5 min (`BYTE_HOST_STATUS_PATH` set); each new problem
  is sent once to the phone through `PushPort` (Plan 08, `get_push()`; skip if None) with
  priority high, and spoken only if it persists 30 min? No: phone only. Cleared problems are
  forgotten so a recurrence alerts again.
- Panel: a small "Servidor" chip/section showing ok/problems via `GET /api/v1/server`
  → `{"ok": bool, "summary": str, "problems": [str]}`.

## Tests
`problems()` table tests; adapter (stale, missing file, bad JSON → unavailable, not a crash);
loop dedupe; tool; route; a bats-free shell check: `bash -n` on both scripts and a test that runs
`host-status.sh` with a fake PATH (stub `docker`, `systemctl`, `tailscale`, `df`) into a tmp dir
and validates the JSON.
