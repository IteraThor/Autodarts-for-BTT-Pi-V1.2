#!/usr/bin/env bash
# =====================================================================================
#  Autodarts for BTT Pi V1.2 (and Raspberry Pi 4 / 5) - one-time setup
#
#  Turns a fresh BTT CB1 "minimal" image, or Raspberry Pi OS Lite (64-bit), into a lean,
#  dedicated Autodarts board:
#    1. repairs the language settings the first boot sometimes gets wrong
#    2. switches off and removes software Autodarts does not need
#    3. updates the system
#    4. installs Autodarts (headless) and starts it with the board
#    5. installs the board software: setup Wi-Fi, http://autodarts.local settings page, updater
#
#  Run it ONCE, logged in as the user you created on first boot (not as root):
#    curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash
#  Beta version of Autodarts instead of the stable one:
#    curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash -s -- --beta
# =====================================================================================
# Everything is inside main() so bash reads the whole script before running it (safe with curl | bash)
main() {
set -euo pipefail

TRACK="stable"
for arg in "$@"; do
  case "$arg" in
    --beta) TRACK="beta" ;;
    *) echo "Unknown option: $arg (only --beta is supported)"; exit 1 ;;
  esac
done

step() { printf '\n\033[1;36m== %s ==\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m%s\033[0m\n' "$*"; }

if [ "$(id -u)" -eq 0 ]; then
  echo "Please run this as your normal user, not as root."
  echo "Log out, log in with the user you created on first boot, and run it again."
  exit 1
fi

# Which board: a Raspberry Pi 4 / 5, else the BTT Pi (CB1)
MODEL="$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)"
case "$MODEL" in
  "Raspberry Pi 4"*|"Raspberry Pi 5"*|"Raspberry Pi Compute Module 4"*|"Raspberry Pi Compute Module 5"*) BOARD="pi" ;;
  "Raspberry Pi"*)
    echo "This is a $MODEL. Autodarts needs a Raspberry Pi 4 or 5."; exit 1 ;;
  *) BOARD="btt" ;;
esac
if [ "$(uname -m)" != "aarch64" ]; then
  echo "This system is $(uname -m). Autodarts needs a 64-bit system:"
  [ "$BOARD" = "pi" ] && echo "flash 'Raspberry Pi OS Lite (64-bit)' and run this again."
  exit 1
fi

echo "Board: ${MODEL:-unknown}"
echo "This sets up Autodarts ($TRACK) on this board. It takes about 10-20 minutes."
echo "You will be asked for your password once (for 'sudo')."
sudo -v
# Keep sudo alive while the script runs
( while true; do sudo -n true; sleep 50; kill -0 "$$" 2>/dev/null || exit; done ) 2>/dev/null &

export DEBIAN_FRONTEND=noninteractive

wait_for_apt() {
  while sudo fuser /var/lib/dpkg/lock-frontend /var/lib/apt/lists/lock >/dev/null 2>&1; do
    echo "   waiting for another update to finish..."; sleep 5
  done
}

# -------------------------------------------------------------------------------------
step "1/5  Repairing language settings"
# The first-boot wizard sometimes cannot detect the time zone and then enables EVERY
# language. Building all of them takes very long and breaks later updates. Keep English
# plus the language that is set now.
current="$(locale 2>/dev/null | sed -n 's/^LANG=//p' | tr -d '"')"
active=$(grep -cvE '^\s*(#|$)' /etc/locale.gen || true)
if [ "${active:-0}" -gt 6 ]; then
  sudo cp /etc/locale.gen /etc/locale.gen.bak
  {
    echo "en_US.UTF-8 UTF-8"
    case "$current" in
      ""|C|C.UTF-8|POSIX|en_US.UTF-8) ;;
      *) grep -E "^#? *${current//./\\.} " /etc/locale.gen.bak | head -1 | sed 's/^# *//' ;;
    esac
  } | sudo tee /etc/locale.gen >/dev/null
  echo "   Reduced $active languages to: $(grep -vE '^\s*(#|$)' /etc/locale.gen | cut -d' ' -f1 | tr '\n' ' ')"
fi
wait_for_apt
sudo dpkg --configure -a
ok "   Languages OK"

# -------------------------------------------------------------------------------------
step "2/5  Switching off what Autodarts does not need"
sudo systemctl disable --now \
  bluetooth bluealsa bluealsa-aplay \
  openvpn \
  rpcbind rpcbind.socket nfs-client.target \
  vnstat \
  unattended-upgrades apt-daily.timer apt-daily-upgrade.timer \
  man-db.timer \
  >/dev/null 2>&1 || true
if [ "$BOARD" = "pi" ]; then
  # Raspberry Pi OS extras: Bluetooth's serial link, mobile modems, the keyboard-shortcut daemon
  sudo systemctl disable --now hciuart ModemManager triggerhappy >/dev/null 2>&1 || true
fi
wait_for_apt
for pkg in bluez bluez-alsa-utils openvpn network-manager-openvpn wireguard-tools \
           rpcbind nfs-common vnstat stress iperf3 fonts-wqy-zenhei unattended-upgrades; do
  if dpkg -s "$pkg" >/dev/null 2>&1; then
    sudo apt-get purge -y -qq "$pkg" >/dev/null 2>&1 && echo "   removed $pkg" || true
  fi
done
sudo apt-get autoremove -y -qq >/dev/null
ok "   Cleaned up"

# -------------------------------------------------------------------------------------
step "3/5  Updating the system"
wait_for_apt
sudo apt-get update -qq
sudo apt-get -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold upgrade -y
sudo apt-get install -y -qq curl ca-certificates >/dev/null
ok "   System up to date"

# -------------------------------------------------------------------------------------
step "4/5  Installing Autodarts ($TRACK)"
if [ "$TRACK" = "beta" ]; then
  curl -fsSL https://autodarts.sh | bash -s -- --headless --beta
else
  curl -fsSL https://autodarts.sh | bash -s -- --headless
fi

# The autodarts command lives in ~/.local/bin
grep -q '.local/bin' "$HOME/.profile" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.profile"
export PATH="$HOME/.local/bin:$PATH"

# Start Autodarts with the board, without anyone logged in
if command -v autodarts >/dev/null 2>&1; then
  autodarts service install </dev/null || true
fi
sudo loginctl enable-linger "$USER" || true

# -------------------------------------------------------------------------------------
step "5/5  Installing the board software (setup Wi-Fi, settings page, updater)"
REPO="IteraThor/Autodarts-for-BTT-Pi-V1.2"
sw_ok=0
if ! command -v nmcli >/dev/null 2>&1; then
  echo "   NetworkManager is missing on this system: skipped (Autodarts itself works without it)."
else
  # dnsmasq hands out addresses on the setup Wi-Fi; avahi makes the board reachable as autodarts.local
  need=()
  for p in python3 dnsmasq-base avahi-daemon; do dpkg -s "$p" >/dev/null 2>&1 || need+=("$p"); done
  wait_for_apt
  [ ${#need[@]} -eq 0 ] || sudo apt-get install -y -qq "${need[@]}" >/dev/null
  sudo systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
  # The board's name on the network: http://autodarts.local
  if [ "$(hostname)" != "autodarts" ]; then
    old="$(hostname)"
    sudo nmcli general hostname autodarts 2>/dev/null || sudo hostnamectl set-hostname autodarts
    sudo sed -i "s/\b${old}\b/autodarts/g" /etc/hosts
    grep -q "\bautodarts\b" /etc/hosts || echo "127.0.1.1   autodarts" | sudo tee -a /etc/hosts >/dev/null
    sudo systemctl restart avahi-daemon >/dev/null 2>&1 || true
    echo "   Board name on the network: autodarts.local"
  fi
  # Installed by this script, not from an SD card image: the updater then ignores image-only requirements
  sudo install -d -m 755 /etc/autodarts-btt
  echo "script $BOARD" | sudo tee /etc/autodarts-btt/setup >/dev/null
  tmp="$(mktemp -d)"
  if curl -fsSL "https://raw.githubusercontent.com/$REPO/main/updater/autodarts-btt-update.py" -o "$tmp/update.py" \
     && sudo python3 "$tmp/update.py" install; then
    sudo systemctl enable autodarts-wifi-portal.service >/dev/null 2>&1 || true
    sw_ok=1
  else
    echo "   The board software could not be installed now. Autodarts itself is ready."
    echo "   Try again later with:  curl -fsSL https://raw.githubusercontent.com/$REPO/main/setup-autodarts.sh | bash"
  fi
  rm -rf "$tmp"
  if [ "$BOARD" = "pi" ] && [ "$(nmcli radio wifi 2>/dev/null)" != "enabled" ]; then
    echo "   Wi-Fi is switched off. For the setup Wi-Fi, set your country: sudo raspi-config"
    echo "   -> Localisation Options -> WLAN Country, then: sudo nmcli radio wifi on"
  fi
fi

# -------------------------------------------------------------------------------------
ip_addr="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo
ok "All done!"
echo
echo "  Restart the board now:    sudo reboot"
echo
echo "  After about a minute, open this in a browser on any device in your network:"
if [ "$sw_ok" = 1 ]; then
  echo "     http://autodarts.local   (or http://${ip_addr:-<board-ip>})"
  echo "  and sign the board in to your Autodarts account. Updates: Settings on that page."
else
  echo "     http://${ip_addr:-<board-ip>}:3180"
  echo "  and connect the board to your Autodarts account."
  echo
  echo "  Updating later (every few weeks):"
  echo "     sudo apt update && sudo apt upgrade -y && autodarts update"
fi
}

main "$@"
