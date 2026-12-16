#!/usr/bin/env bash
# Installs the nightly cleanup timer for this user (no root). Remove with: systemctl --user disable --now nexus-nightly-cleanup.timer
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
dest="$HOME/.config/systemd/user"
mkdir -p "$dest"
cp "$here/nexus-nightly-cleanup.service" "$here/nexus-nightly-cleanup.timer" "$dest/"
systemctl --user import-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now nexus-nightly-cleanup.timer
systemctl --user list-timers nexus-nightly-cleanup.timer --no-pager
