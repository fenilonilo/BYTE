#!/usr/bin/env bash
# Installs the host status snapshot as a systemd user timer (every 2 min). No sudo:
#   bash deploy/host-status/install-host-status.sh
# Byte reads ~/byte/host-status/status.json through docker-compose.host.yml (read-only mount).
set -euo pipefail
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT=$HOME/byte/host-status
install -d -m 755 "$OUT"
U=~/.config/systemd/user; mkdir -p "$U"
cat > "$U/host-status.service" << X
[Unit]
Description=Server health snapshot for Byte
[Service]
Type=oneshot
Environment=OUT=$OUT
ExecStart=/usr/bin/bash $SRC/host-status.sh
Nice=15
X
cat > "$U/host-status.timer" << 'X'
[Unit]
Description=Server health snapshot every 2 minutes
[Timer]
OnBootSec=30
OnUnitActiveSec=2min
[Install]
WantedBy=timers.target
X
systemctl --user daemon-reload
systemctl --user enable --now host-status.timer
systemctl --user start host-status.service
systemctl --user list-timers host-status.timer --no-pager
