#!/usr/bin/env bash
# Installs the documents worker (Spec 9) on the host. Run once from the owner's account, and
# again after changing deploy/docs-worker/ (safe to repeat):
#   sudo bash deploy/docs-worker/install-docs-worker.sh
# Creates the system user byte-docs (its own claude install and login, none of the owner's
# config), the shared folder /srv/byte-docs, a copy of the worker in /opt/byte-docs (byte-docs
# cannot read the owner's home), Playwright's Chromium for the PDF, and the systemd units
# (byte-docs.path, byte-docs.service, byte-docs-boot.timer).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
OWNER=${SUDO_USER:?run with sudo from the owner account}
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HOME_DIR=/var/lib/byte-docs
DOCS=/srv/byte-docs
OPT=/opt/byte-docs

apt-get install -y -qq python3-venv curl > /dev/null
id byte-docs > /dev/null 2>&1 \
  || useradd --system --user-group --create-home --home-dir "$HOME_DIR" --shell /bin/bash byte-docs
usermod -aG byte-docs "$OWNER"

install -d -o byte-docs -g byte-docs -m 2770 "$DOCS" "$DOCS/inbox"
install -d -m 755 "$OPT"
install -m 755 "$SRC/docs-worker.sh" "$OPT/docs-worker.sh"
install -m 644 "$SRC/prompt.md" "$SRC/render_pdf.py" "$OPT/"
[ -x "$OPT/venv/bin/python" ] || python3 -m venv "$OPT/venv"
"$OPT/venv/bin/pip" install -q --upgrade playwright
PLAYWRIGHT_BROWSERS_PATH=$OPT/browsers "$OPT/venv/bin/playwright" install --with-deps chromium

[ -x "$HOME_DIR/.local/bin/claude" ] \
  || sudo -u byte-docs -H bash -c 'cd && curl -fsSL https://claude.ai/install.sh | bash'

cat > /etc/systemd/system/byte-docs.path << 'X'
[Unit]
Description=Byte documents inbox
[Path]
DirectoryNotEmpty=/srv/byte-docs/inbox
[Install]
WantedBy=multi-user.target
X
cat > /etc/systemd/system/byte-docs.service << X
[Unit]
Description=Byte documents worker (Claude Code)
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=0
[Service]
Type=oneshot
User=byte-docs
UMask=0007
TimeoutStartSec=infinity
Environment=CLAUDE_BIN=$HOME_DIR/.local/bin/claude
Environment=PLAYWRIGHT_BROWSERS_PATH=$OPT/browsers
Environment=DISABLE_AUTOUPDATER=1
ExecStart=/usr/bin/bash $OPT/docs-worker.sh
Nice=10
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$DOCS $HOME_DIR
PrivateTmp=yes
NoNewPrivileges=yes
X
# A run after each boot fails a job the reboot cut off, even with an empty inbox. A timer, not
# WantedBy=multi-user.target: a oneshot wanted by a target would hold the boot for a whole job.
cat > /etc/systemd/system/byte-docs-boot.timer << 'X'
[Unit]
Description=Byte documents worker after boot (sweeps interrupted jobs)
[Timer]
OnBootSec=2min
Unit=byte-docs.service
[Install]
WantedBy=timers.target
X
systemctl daemon-reload
systemctl disable byte-docs.service 2> /dev/null || true # enabled by an earlier install
systemctl enable --now byte-docs.path byte-docs-boot.timer

cat << X

Done. Two steps left:
  1. Log in to Claude once as the worker (same Claude account):
       sudo -u byte-docs -i claude
  2. In ~/byte/.env:
       BYTE_DOCS_GID=$(getent group byte-docs | cut -d: -f3)
     and add docker-compose.docs.yml to COMPOSE_FILE, e.g.
       COMPOSE_FILE=docker-compose.yml:docker-compose.docs.yml
     then: docker compose up -d --build
$OWNER joins the byte-docs group at the next login (to open /srv/byte-docs/<id>/index.html).
The worker's claude never updates itself: update it by hand (sudo -u byte-docs -i claude update)
and re-run the confinement spike after each update.
X
