#!/bin/bash
# Board software: puts this version's system pieces in place (packed as install.sh in every release).
# Run by the updater as root from the version's folder, right after /opt/autodarts-btt/current points
# here. Safe to run again, also when going back to an older version. Only replaces files that differ.
# Never touched: settings, sign-ins, Wi-Fi, which services are switched on or off.
set -euo pipefail
cd "$(dirname "$0")"
CUR=/opt/autodarts-btt/current
# the user Autodarts runs as: "autodarts" on the image; on a board set up with setup-autodarts.sh
# (BTT or Raspberry Pi) whoever ran it
board_user() {
  local p
  for p in /home/*/.local/share/autodarts/autodarts /home/*/.config/systemd/user/autodarts.service; do
    if [ -e "$p" ]; then stat -c %U "$p"; return; fi
  done
  if getent passwd autodarts >/dev/null; then echo autodarts; return; fi
  getent passwd | awk -F: '$3 >= 1000 && $3 < 60000 && $6 ~ /^\/home\// {print $1; exit}'
}
U=$(board_user)
[ -n "$U" ] || { echo "No user for Autodarts found"; exit 1; }
UH=$(getent passwd "$U" | cut -d: -f6)
UID_=$(id -u "$U")
SPLASH=/opt/scoreboard-splash
B=scoreboard/boot
echo "Board software $(cat VERSION) (before: ${PREVIOUS_VERSION:-none})"

put() {  # put FILE TARGET MODE [OWNER]: replace the target only when it differs, in one step
  local src=$1 dst=$2 mode=$3 owner=${4:-root}
  if [ -e "$dst" ] && cmp -s "$src" "$dst" && [ "$(stat -c %a "$dst")" = "$mode" ]; then return 0; fi
  install -D -m "$mode" -o "$owner" -g "$owner" "$src" "$dst.new.$$"
  mv -f "$dst.new.$$" "$dst"
  echo "  updated $dst"
}

# --- the scoreboard's settings, sign-in and last game stay in ~/scoreboard (its program: $CUR/scoreboard)
install -d -o "$U" -g "$U" -m 775 "$UH/scoreboard"

# --- boot picture and fast start (every SD card image has them)
if [ -d "$SPLASH" ]; then
  for f in splash.py splash.bgr splash-bar.bgr splash-bar.txt show-splash.sh preload.py dhcp-delay.sh sd-tidy.py; do
    put "$B/$f" "$SPLASH/$f" 644
  done
  sh -n "$B/init.sh"
  sh -n "$B/screen.sh"
  sh -n "$B/adopt.sh"
  sh -n "$B/run.sh"
  put "$B/adopt.sh" "$SPLASH/adopt" 755         # before the service that uses it
  put "$B/run.sh" "$SPLASH/run" 755
  put "$B/init.sh" "$SPLASH/init" 755          # the kernel starts this first: checked above
  put "$B/screen.sh" "$SPLASH/screen" 755
  for l in "$SPLASH"/preload*.list; do         # lists made before the updater name the old program folder
    if [ -f "$l" ] && grep -q "$UH/scoreboard/" "$l"; then
      sed -i "s#$UH/scoreboard/#$CUR/scoreboard/#g" "$l"; echo "  $l: new program folder"
    fi
  done
  # the Rust scoreboard reads only itself and the fonts at start: the lists made for the Python one
  # (its modules, ~20 MB) would only slow the boot - replaced by a short one (make_preload.py makes exact ones)
  if [ -x scoreboard-rs/scoreboard ] && [ -f "$SPLASH/preload.list" ] && ! grep -q scoreboard-rs "$SPLASH/preload.list"; then
    tmp=$(mktemp)
    for f in "$CUR/scoreboard-rs/scoreboard" "$CUR"/scoreboard/fonts/*.otf; do
      echo "0 $(stat -L -c %s "$f") $f"
    done > "$tmp"
    put "$tmp" "$SPLASH/preload.list" 644
    : > "$tmp"; put "$tmp" "$SPLASH/preload-later.list" 644
    rm -f "$tmp"
  fi
  for f in scoreboard.service scoreboard-splash.service scoreboard-cpu-normal.service scoreboard-cpu-normal.timer; do
    put "$B/$f" "/etc/systemd/system/$f" 644
  done
  put "$B/90-scoreboard-dhcp-delay.rules" /etc/udev/rules.d/90-scoreboard-dhcp-delay.rules 644
  # keeps the SD card's safety log short (quick start after a power cut): switched on when first added
  new_tidy=0; [ -e /etc/systemd/system/scoreboard-sd-tidy.timer ] || new_tidy=1
  for f in scoreboard-sd-tidy.service scoreboard-sd-tidy.timer; do
    put "$B/$f" "/etc/systemd/system/$f" 644
  done
  if [ $new_tidy = 1 ]; then systemctl daemon-reload; systemctl enable --now scoreboard-sd-tidy.timer >/dev/null 2>&1 && echo "  SD card tidy switched on"; fi
fi

# --- setup portal (autodarts.local, the setup Wi-Fi): runs from $CUR/wifi-portal
put wifi-portal/autodarts-wifi-portal.service /etc/systemd/system/autodarts-wifi-portal.service 644
d=/etc/systemd/system/autodarts-wifi-portal.service.d
tmp=$(mktemp)
printf '[Service]\n# Board software updates: the portal runs from the version in use\nExecStart=\nExecStart=/usr/bin/python3 -u %s/wifi-portal/portal.py\n' "$CUR" > "$tmp"
put "$tmp" "$d/board-software.conf" 644
rm -f "$tmp"
if [ -d /usr/local/lib/autodarts-wifi-portal ]; then
  rm -rf /usr/local/lib/autodarts-wifi-portal; echo "  old portal folder removed: /usr/local/lib/autodarts-wifi-portal"
fi

# --- Autodarts' own automatic updates: refresh the files where they are installed (on/off stays)
if [ -e "$UH/.local/bin/autodarts-auto-update" ]; then
  put auto-update/autodarts-auto-update "$UH/.local/bin/autodarts-auto-update" 755 "$U"
  for f in autodarts-update.service autodarts-update.timer; do
    if [ -e "$UH/.config/systemd/user/$f" ]; then put "auto-update/$f" "$UH/.config/systemd/user/$f" 644 "$U"; fi
  done
  sudo -u "$U" XDG_RUNTIME_DIR="/run/user/$UID_" systemctl --user daemon-reload 2>/dev/null || true
fi

# --- the updater itself: a daily check, and the install started by the Update buttons
for f in autodarts-btt-check.service autodarts-btt-check.timer autodarts-btt-install.service; do
  put "updater/$f" "/etc/systemd/system/$f" 644
done
s=/etc/sudoers.d/autodarts-btt-update
rule=$(mktemp)
sed "s/^autodarts /$U /" updater/sudoers-autodarts-btt > "$rule"   # the rule names the board's user
if ! cmp -s "$rule" "$s"; then
  install -m 440 "$rule" "$s.new"
  if visudo -cqf "$s.new"; then mv -f "$s.new" "$s"; echo "  updated $s"; else echo "  sudoers rule not valid - kept the old one"; fi
  rm -f "$s.new"
fi
rm -f "$rule"
install -d -m 755 /etc/autodarts-btt

# --- kernel and boot loader stay at the image's version: the fast start changed how they boot, so a
#     system update must not replace them (a newer kernel comes with a new image). Only on boards with the
#     fast start ($SPLASH): a Raspberry Pi, or a board set up with the script, keeps normal kernel updates.
hold=""
if [ -d "$SPLASH" ]; then
  hold=$( { dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' 'linux-image-*' 'linux-dtb-*' 'linux-u-boot-*' \
           'armbian-bsp-cli-*' 2>/dev/null || true; } | awk '$1 ~ /^[hi]i/ {print $2}')
fi
held=$(apt-mark showhold)
for p in $hold; do
  if ! printf '%s\n' "$held" | grep -qx "$p"; then apt-mark hold "$p" >/dev/null && echo "  held back: $p"; fi
done

systemctl daemon-reload
udevadm control --reload 2>/dev/null || true

# --- boards from before the updater had the scoreboard program in ~/scoreboard: removed only now that
#     the services start it from $CUR (a scoreboard still running the old files gets restarted anyway)
for old in scoreboard.py start.py sb fonts boot __pycache__ scoreboard.service scoreboard.py.before-design \
           setup-console.sh setup-power.sh setup-root.sh setup-sudo.sh; do
  if [ -e "$UH/scoreboard/$old" ]; then rm -rf "${UH:?}/scoreboard/$old"; echo "  old program file removed: ~/scoreboard/$old"; fi
done
systemctl enable autodarts-btt-check.timer >/dev/null 2>&1
systemctl start autodarts-btt-check.timer
echo "Done."
