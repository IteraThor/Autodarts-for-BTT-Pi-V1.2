#!/bin/bash
# Everything for the fastest start (on top of setup-fast.sh and setup-wifi-fast.sh; the packed kernel:
# setup-kernel-gz.sh).
# Run with: sudo bash ~/scoreboard/boot/setup-max.sh    Backups end in .before-max
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"   # this folder (on the board: /opt/autodarts-btt/current/scoreboard/boot)
B=/boot
D=/opt/scoreboard-splash

echo "== 1/8  Boot picture straight after Linux starts, files read early ..."
mkdir -p $D
cp "$SRC/splash.py" "$SRC/splash.bgr" "$SRC/splash-bar.bgr" "$SRC/splash-bar.txt" "$SRC/show-splash.sh" "$SRC/preload.py" "$SRC/dhcp-delay.sh" "$SRC/sd-tidy.py" $D/
install -m 755 "$SRC/init.sh" $D/init
install -m 755 "$SRC/screen.sh" $D/screen
install -m 755 "$SRC/adopt.sh" $D/adopt
install -m 755 "$SRC/run.sh" $D/run
sh -n $D/init && sh -n $D/screen && sh -n $D/adopt && sh -n $D/run
[ -x $D/init ] && [ -x /usr/bin/cat ] && [ -e /sbin/init ]
rm -f $D/wifi-kick.sh

echo "== 2/8  Scoreboard starts at once and reports when it is on the screen (only with a screen at boot) ..."
cp "$SRC/scoreboard.service" "$SRC/scoreboard-splash.service" \
   "$SRC/scoreboard-cpu-normal.service" "$SRC/scoreboard-cpu-normal.timer" \
   "$SRC/scoreboard-sd-tidy.service" "$SRC/scoreboard-sd-tidy.timer" /etc/systemd/system/
# The mode is decided at boot only. Plug-in handling of an earlier version: removed (it never lit the
# screen, and a loose cable could have stopped the scoreboard during a game).
rm -f /etc/udev/rules.d/91-scoreboard-screen.rules /etc/systemd/system/scoreboard-screen.service \
      $D/screen-changed.sh

echo "== 3/8  Not needed in the first seconds: start after the scoreboard and the network service ..."
# Only units that nothing in the base system waits for: a unit the base system waits for (e.g. one
# WantedBy=basic.target) must not wait for NetworkManager, which itself waits for the base system.
# armbian-led-state (WantedBy=basic.target) and armbian-zram-config (armbian-ramlog waits for it, and
# the base system waits for armbian-ramlog) both made such a loop: systemd then dropped NetworkManager.
rm -f /etc/systemd/system/armbian-led-state.service.d/after-scoreboard.conf
mkdir -p /etc/systemd/system/armbian-zram-config.service.d
printf '[Unit]\n# scoreboard fast start: after its first picture (never after NetworkManager: loop)\nAfter=scoreboard.service\n' \
  > /etc/systemd/system/armbian-zram-config.service.d/after-scoreboard.conf
AFTER_NM="avahi-daemon alsa-restore ssh cron chrony"
for u in $AFTER_NM; do
  mkdir -p "/etc/systemd/system/$u.service.d"
  printf '[Unit]\n# scoreboard fast start: after its first picture and once NetworkManager runs\nAfter=scoreboard.service NetworkManager.service\n' \
    > "/etc/systemd/system/$u.service.d/after-scoreboard.conf"
done
# NetworkManager add-ons this board cannot use (mobile modem, Bluetooth, DSL, network teaming): moved
# aside so they are not loaded. Undo: dpkg-divert --local --rename --remove <path> for each.
d=/usr/lib/aarch64-linux-gnu/NetworkManager/disabled-by-scoreboard
for f in /usr/lib/aarch64-linux-gnu/NetworkManager/*/libnm-device-plugin-{wwan,bluetooth,adsl,team}.so; do
  [ -e "$f" ] || continue
  case "$f" in "$d"/*) continue ;; esac
  mkdir -p $d
  dpkg-divert --local --rename --divert "$d/$(basename "$f")" --add "$f" >/dev/null
done
# Armbian counts the available system updates (for the login message) at every boot: ~23 s of work
# right while the board signs in and Autodarts starts. Now 3 minutes later, at low priority. Its file
# is moved aside (a name with a dot: cron skips it). Undo: rm /etc/cron.d/scoreboard-apt-updates;
# dpkg-divert --local --rename --remove /etc/cron.d/armbian-updates
if [ -e /etc/cron.d/armbian-updates ] || [ -e /etc/cron.d/armbian-updates.disabled-by-scoreboard ]; then
  dpkg-divert --local --rename --divert /etc/cron.d/armbian-updates.disabled-by-scoreboard \
    --add /etc/cron.d/armbian-updates >/dev/null
  cat > /etc/cron.d/scoreboard-apt-updates <<'CRON'
# Armbian's count of available updates (login message), moved by the scoreboard setup (setup-max.sh):
# at the boot it ran for ~23 s while the board signs in. Now 3 minutes after the boot, at low priority.
@reboot root sleep 180 && nice -n 19 ionice -c 3 /usr/lib/armbian/armbian-apt-updates
@daily root nice -n 19 ionice -c 3 /usr/lib/armbian/armbian-apt-updates
CRON
fi
systemctl disable armbian-hardware-monitor.service >/dev/null 2>&1 || true
systemctl mask systemd-binfmt.service >/dev/null 2>&1 || true

echo "== 4/8  Network service and system start without waiting ..."
# /boot (the small FAT partition) is mounted alongside the start instead of being waited for;
# the two services that read it wait for it themselves
[ -f /etc/fstab.before-max ] || cp /etc/fstab /etc/fstab.before-max
sed -i -E '/[[:space:]]\/boot[[:space:]]+vfat[[:space:]]/ { /nofail/! s/(vfat[[:space:]]+)([^[:space:]]+)/\1\2,nofail/ }' /etc/fstab
grep -E '[[:space:]]/boot[[:space:]]' /etc/fstab
findmnt --verify --tab-file /etc/fstab >/dev/null || { cp /etc/fstab.before-max /etc/fstab; echo "fstab check failed - restored"; exit 1; }
for u in rc-local autodarts-ssh-on-request autodarts-wifi-portal; do
  mkdir -p "/etc/systemd/system/$u.service.d"
  printf '[Unit]\n# /boot is mounted alongside the start (nofail): wait for it here\nRequiresMountsFor=/boot\n' \
    > "/etc/systemd/system/$u.service.d/needs-boot.conf"
done
# NetworkManager asks the host name service at start-up: start that alongside, not on request
mkdir -p /etc/systemd/system/NetworkManager.service.d
printf '[Unit]\n# scoreboard fast start: ready when NetworkManager asks for it\nWants=systemd-hostnamed.service\n' \
  > /etc/systemd/system/NetworkManager.service.d/hostnamed-alongside.conf
# Armbian's hardware tuning runs alongside the start instead of before it
src=$(systemctl show -p FragmentPath --value armbian-hardware-optimize.service)
if [ -f "$src" ] && [ "$src" != /etc/systemd/system/armbian-hardware-optimize.service ]; then
  sed 's/^Before=basic.target$/# Before=basic.target  (scoreboard fast start: runs alongside)/' "$src" \
    > /etc/systemd/system/armbian-hardware-optimize.service
fi

echo "== 5/8  Wi-Fi address in 0.6 s instead of 3 s ..."
cp "$SRC/90-scoreboard-dhcp-delay.rules" /etc/udev/rules.d/
rm -f /etc/NetworkManager/conf.d/zz-99-boot-debug.conf
if [ -e /etc/systemd/system/scoreboard-wifi-kick.service ]; then
  systemctl disable scoreboard-wifi-kick.service >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/scoreboard-wifi-kick.service
fi
systemctl daemon-reload
udevadm control --reload
systemctl enable scoreboard-cpu-normal.timer >/dev/null
systemctl enable scoreboard-sd-tidy.timer >/dev/null   # quick start after a power cut
[ -e /sys/class/net/wlan0 ] && sh $D/dhcp-delay.sh wlan0

echo "== 6/8  Kernel: start script + full processor speed during boot ..."
[ -f "$B/armbianEnv.txt.before-max" ] || cp "$B/armbianEnv.txt" "$B/armbianEnv.txt.before-max"
grep -q '^extraargs=.*init=/opt/scoreboard-splash/init' "$B/armbianEnv.txt" || \
  sed -i 's|^extraargs=\(.*\)|extraargs=\1 init=/opt/scoreboard-splash/init|' "$B/armbianEnv.txt"
grep -q '^extraargs=.*cpufreq.default_governor' "$B/armbianEnv.txt" || \
  sed -i 's|^extraargs=\(.*\)|extraargs=\1 cpufreq.default_governor=performance|' "$B/armbianEnv.txt"
grep -n '^extraargs' "$B/armbianEnv.txt"
cat > "$B/scoreboard-RECOVERY.txt" <<'TXT'
If the Pi does not start any more after the scoreboard's fast-start changes, put this SD card into
a computer and open this drive:
1. Open armbianEnv.txt and delete the words  init=/opt/scoreboard-splash/init  (keep the rest of the
   line), save. Try the Pi again.
2. Still not starting: delete boot.scr and rename boot.scr.before-fast to boot.scr.

If the board starts but has no network after a setup change, add to the extraargs line in armbianEnv.txt:
  systemd.mask=armbian-led-state.service systemd.mask=armbian-zram-config.service
(skips those two services for that start; remove again afterwards)
TXT

echo "== 7/8  Record what the scoreboard reads while it starts (restarts it once) ..."
if sh $D/screen; then
  python3 "$SRC/make_preload.py"
else
  echo "No screen connected: kept the lists from before (they are made with the touchscreen plugged in)"
fi

echo "== 8/8  Check ..."
if journalctl -b -o cat 2>/dev/null | grep -qiE "ordering cycle"; then echo "WARNING: ordering cycle in this boot's log"; fi
# loop check: nothing that waits for NetworkManager may be something NetworkManager itself waits for
before_nm=$(systemctl list-dependencies --after --all --plain --no-pager NetworkManager.service 2>/dev/null)
for u in $AFTER_NM armbian-zram-config armbian-led-state; do
  printf '%s\n' "$before_nm" | grep -qE "[[:space:]]$u\.service$" && \
    systemctl show -p After --value "$u.service" | grep -qw NetworkManager.service && \
    echo "WARNING: loop: $u waits for NetworkManager, which waits for $u"
done
systemctl list-dependencies --after --all --plain --no-pager scoreboard.service 2>/dev/null | \
  grep -qE "zram|ramlog|basic.target|sysinit.target" && echo "WARNING: scoreboard waits for the base system"
systemd-analyze verify /etc/systemd/system/scoreboard.service 2>&1 | grep -v "^$" || true
tc qdisc show dev wlan0 | head -2
echo "Done."
