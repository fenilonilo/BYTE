#!/usr/bin/env bash
# Writes a health snapshot of this server for Byte (read-only mount). Holds no secrets and
# prints none: only container names/states, disk and memory figures, backup age, tailscale.
# A missing tool leaves its field null. Runs as the owner (user timer).
set -Eeuo pipefail
export LC_ALL=C
OUT=${OUT:-$HOME/byte/host-status}
DRIVE=${DRIVE:-/srv/drive}
BACKUPS=${BACKUPS:-$DRIVE/backups}
mkdir -p "$OUT"

has() { command -v "$1" > /dev/null 2>&1; }

DOCKER_PS=""; has docker && DOCKER_PS=$(timeout 10 docker ps -a --format '{{json .}}' 2> /dev/null || true)
TAILSCALE=""; has tailscale && TAILSCALE=$(timeout 10 tailscale status --json 2> /dev/null || true)
BACKUP_SVC=""; has systemctl && BACKUP_SVC=$(systemctl --user show server-backup.service -p Result -p ExecMainExitTimestamp 2> /dev/null || true)
MOUNTS=/; has mountpoint && mountpoint -q "$DRIVE" 2> /dev/null && MOUNTS="/ $DRIVE"
# shellcheck disable=SC2086
DF=""; has df && DF=$(df -P -B1 $MOUNTS 2> /dev/null || true)
BACKUP_DIR=""
if [ -d "$BACKUPS" ]; then
  BACKUP_DIR=$(find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended \
    -regex '.*/[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}' -printf '%f\n' 2> /dev/null | sort | tail -n 1 || true)
fi

TMP=$(mktemp "$OUT/.status.XXXXXX")
trap 'rm -f "$TMP"' EXIT
DOCKER_PS=$DOCKER_PS TAILSCALE=$TAILSCALE BACKUP_SVC=$BACKUP_SVC DF=$DF BACKUP_DIR=$BACKUP_DIR \
  python3 - > "$TMP" << 'PY'
import datetime as dt
import json
import os
import re

env = os.environ


def attempt(fn):
    try:
        return fn()
    except Exception:
        return None


def meminfo():
    kb = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":")
            kb[k] = int(v.split()[0]) * 1024
    return {"total": kb["MemTotal"], "available": kb["MemAvailable"]}


def disks():
    rows = env["DF"].splitlines()[1:]
    out = []
    for row in rows:
        c = row.split()
        size, used = int(c[1]), int(c[2])
        out.append({"mount": c[5], "size": size, "used": used, "pct": round(100 * used / size) if size else 0})
    return out or None


def containers():
    if not env["DOCKER_PS"].strip():
        return None
    out = []
    for line in env["DOCKER_PS"].splitlines():
        c = json.loads(line)
        m = re.search(r"\((healthy|unhealthy|health: starting)\)", c.get("Status", ""))
        out.append({"name": c["Names"], "state": c["State"], "health": m.group(1) if m else None})
    return out


def backup():
    last = env["BACKUP_DIR"].strip()
    svc = dict(l.split("=", 1) for l in env["BACKUP_SVC"].splitlines() if "=" in l)
    when = None
    if last:
        when = dt.datetime.strptime(last, "%Y-%m-%d-%H%M%S").astimezone().isoformat(timespec="seconds")
    return {"last_dir_time": when, "last_result": svc.get("Result") or None}


def tailscale():
    if not env["TAILSCALE"].strip():
        return None
    return {"online": json.loads(env["TAILSCALE"]).get("BackendState") == "Running"}


def uptime():
    with open("/proc/uptime") as f:
        return int(float(f.read().split()[0]))


def load():
    with open("/proc/loadavg") as f:
        return [float(x) for x in f.read().split()[:3]]


print(json.dumps({
    "time": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    "uptime_s": attempt(uptime),
    "load": attempt(load),
    "mem": attempt(meminfo),
    "disks": attempt(disks),
    "containers": attempt(containers),
    "backup": attempt(backup),
    "tailscale": attempt(tailscale),
}))
PY
chmod 644 "$TMP"
mv -f "$TMP" "$OUT/status.json"
trap - EXIT
