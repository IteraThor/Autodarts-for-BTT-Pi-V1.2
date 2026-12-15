#!/usr/bin/env bash
# Turns on automatic Autodarts updates (after start-up and every night).
# Run as the user that runs Autodarts, WITHOUT sudo:  bash install.sh
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" -ne 0 ] || { echo "Please run without sudo, as the Autodarts user."; exit 1; }

install -Dm 0755 autodarts-auto-update "$HOME/.local/bin/autodarts-auto-update"
install -Dm 0644 autodarts-update.service "$HOME/.config/systemd/user/autodarts-update.service"
install -Dm 0644 autodarts-update.timer "$HOME/.config/systemd/user/autodarts-update.timer"
systemctl --user daemon-reload
systemctl --user enable --now autodarts-update.timer
echo "Automatic Autodarts updates are on."
systemctl --user list-timers autodarts-update.timer --no-pager
