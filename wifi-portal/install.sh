#!/usr/bin/env bash
# Installs the Autodarts setup helper (Wi-Fi setup portal + autodarts.local sign-in page).
# Run with sudo from this folder:  sudo bash install.sh
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo:  sudo bash install.sh"; exit 1; }

# dnsmasq hands out addresses on the setup Wi-Fi; avahi makes the board reachable as autodarts.local
need=()
command -v dnsmasq >/dev/null 2>&1 || [ -x /usr/sbin/dnsmasq ] || need+=(dnsmasq-base)
[ -x /usr/sbin/avahi-daemon ] || need+=(avahi-daemon)
if [ ${#need[@]} -gt 0 ]; then
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need[@]}"
fi
systemctl enable --now avahi-daemon >/dev/null 2>&1 || true

# The board's name on the network: http://autodarts.local
if [ "$(hostname)" != "autodarts" ]; then
  old="$(hostname)"
  nmcli general hostname autodarts 2>/dev/null || hostnamectl set-hostname autodarts
  sed -i "s/\b${old}\b/autodarts/g" /etc/hosts
  grep -q "\bautodarts\b" /etc/hosts || echo "127.0.1.1   autodarts" >> /etc/hosts
  systemctl restart avahi-daemon || true
fi

install -d /usr/local/lib/autodarts-wifi-portal
install -m 0755 portal.py /usr/local/lib/autodarts-wifi-portal/portal.py
install -m 0644 maintenance.py /usr/local/lib/autodarts-wifi-portal/maintenance.py
# the automatic-update files, so the settings page can switch automatic updates on
if [ -d ../auto-update ]; then
  install -d /usr/local/lib/autodarts-wifi-portal/auto-update
  install -m 0755 ../auto-update/install.sh ../auto-update/autodarts-auto-update /usr/local/lib/autodarts-wifi-portal/auto-update/
  install -m 0644 ../auto-update/autodarts-update.service ../auto-update/autodarts-update.timer /usr/local/lib/autodarts-wifi-portal/auto-update/
fi
install -m 0644 autodarts-wifi-portal.service /etc/systemd/system/autodarts-wifi-portal.service
systemctl daemon-reload
systemctl enable autodarts-wifi-portal.service >/dev/null
systemctl restart autodarts-wifi-portal.service
echo "Setup helper installed. Open http://autodarts.local on a phone in the same Wi-Fi."
echo "Without a network for a minute, the board opens the Wi-Fi 'Autodarts-Setup'."
