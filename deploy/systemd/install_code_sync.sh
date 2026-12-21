#!/usr/bin/env bash
# Installs the morning code-sync timer for this user (no root). Remove with: systemctl --user disable --now nexus-code-sync.timer
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
dest="$HOME/.config/systemd/user"
mkdir -p "$dest"
cp "$here/nexus-code-sync.service" "$here/nexus-code-sync.timer" "$dest/"
systemctl --user daemon-reload
systemctl --user enable --now nexus-code-sync.timer
systemctl --user list-timers nexus-code-sync.timer --no-pager
