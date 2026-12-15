#!/bin/bash
# Fast start for the touchscreen scoreboard. Run with: sudo bash ~/scoreboard/boot/setup-fast.sh
# Backups of every changed system file end in .before-fast
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"   # this folder (on the board: /opt/autodarts-btt/current/scoreboard/boot)
B=/boot

echo "== 1/6  Boot picture with loading bar ..."
mkdir -p /opt/scoreboard-splash /var/lib/scoreboard-splash
cp "$SRC/splash.py" "$SRC/splash.bgr" "$SRC/splash-bar.bgr" "$SRC/splash-bar.txt" "$SRC/show-splash.sh" /opt/scoreboard-splash/
# screen check: both services run only with a screen connected at boot (headless board: skipped)
install -m 755 "$SRC/screen.sh" /opt/scoreboard-splash/screen
cp "$SRC/scoreboard-splash.service" /etc/systemd/system/

echo "== 2/6  Scoreboard starts right away (only with a screen connected at boot) ..."
cp "$SRC/scoreboard.service" /etc/systemd/system/scoreboard.service
rm -f /home/autodarts/.config/systemd/user/default.target.wants/scoreboard.service
systemctl daemon-reload
systemctl disable scoreboard.service scoreboard-splash.service >/dev/null 2>&1 || true
systemctl enable scoreboard.service scoreboard-splash.service

echo "== 3/6  No boot text on the screen ..."
[ -f "$B/armbianEnv.txt.before-fast" ] || cp "$B/armbianEnv.txt" "$B/armbianEnv.txt.before-fast"
# BTT's boot script: "cancel_lcd" = messages to the serial port only, nothing on the screen
sed -i 's|^console=.*|console=cancel_lcd|' "$B/armbianEnv.txt"
grep -q '^console=' "$B/armbianEnv.txt" || echo 'console=cancel_lcd' >> "$B/armbianEnv.txt"
grep -q '^extraargs=.*quiet' "$B/armbianEnv.txt" || sed -i 's|^extraargs=\(.*\)|extraargs=\1 quiet|' "$B/armbianEnv.txt"
grep -q '^extraargs=.*logo.nologo' "$B/armbianEnv.txt" || sed -i 's|^extraargs=\(.*\)|extraargs=\1 logo.nologo|' "$B/armbianEnv.txt"

echo "== 4/6  Boot without the initramfs (saves about 5 seconds) ..."
ROOTDEV=$(findmnt -no SOURCE /)
PARTUUID=""
for l in /dev/disk/by-partuuid/*; do
  [ "$(readlink -f "$l")" = "$ROOTDEV" ] && PARTUUID=$(basename "$l")
done
if [ -n "$PARTUUID" ] && grep -q 'load ${devtype} ${devnum} ${ramdisk_addr_r} ${prefix}uInitrd' "$B/boot.cmd" \
   && grep -q 'booti ${kernel_addr_r} ${ramdisk_addr_r} ${fdt_addr_r}' "$B/boot.cmd" \
   && grep -q '^CONFIG_EXT4_FS=y' "/boot/config-$(uname -r)" && grep -q '^CONFIG_MMC_SUNXI=y' "/boot/config-$(uname -r)"; then
  [ -f "$B/boot.cmd.before-fast" ] || cp "$B/boot.cmd" "$B/boot.cmd.before-fast"
  [ -f "$B/boot.scr.before-fast" ] || cp "$B/boot.scr" "$B/boot.scr.before-fast"
  sed -i 's|^load ${devtype} ${devnum} ${ramdisk_addr_r} ${prefix}uInitrd|# scoreboard: no initramfs # load ${devtype} ${devnum} ${ramdisk_addr_r} ${prefix}uInitrd|' "$B/boot.cmd"
  sed -i 's|^booti ${kernel_addr_r} ${ramdisk_addr_r} ${fdt_addr_r}|booti ${kernel_addr_r} - ${fdt_addr_r}|' "$B/boot.cmd"
  sed -i "s|^rootdev=.*|rootdev=PARTUUID=$PARTUUID|" "$B/armbianEnv.txt"
  mkimage -C none -A arm -T script -d "$B/boot.cmd" "$B/boot.scr" >/dev/null
  cat > "$B/scoreboard-RECOVERY.txt" <<'TXT'
If the Pi does not start any more after the scoreboard's "fast start" change:
put this SD card into a computer, open this drive, delete boot.scr and
rename boot.scr.before-fast to boot.scr. Then put the card back - the Pi starts as before.
TXT
  echo "   root = PARTUUID=$PARTUUID"
else
  echo "   skipped (this boot script looks different - nothing changed here)"
fi
grep -n '^console\|^extraargs\|^rootdev' "$B/armbianEnv.txt"

echo "== 5/6  Switching off what the board does not need at start ..."
for u in rsyslog.service e2scrub_reap.service e2scrub_all.timer rng-tools-debian.service \
         keyboard-setup.service console-setup.service; do
  systemctl disable "$u" >/dev/null 2>&1 && echo "   off: $u" || true
done
for u in plymouth-start plymouth-read-write plymouth-quit plymouth-quit-wait; do
  systemctl mask "$u.service" >/dev/null 2>&1 || true
done
# no disk check of the small boot partition at every start (the main partition is still checked)
[ -f /etc/fstab.before-fast ] || cp /etc/fstab /etc/fstab.before-fast
sed -i -E 's|^(UUID=[0-9A-Fa-f-]+[[:space:]]+/boot[[:space:]]+vfat[[:space:]]+[^[:space:]]+[[:space:]]+0[[:space:]]+)2[[:space:]]*$|\10|' /etc/fstab
findmnt --verify >/dev/null 2>&1 || { echo "   fstab check failed - putting it back"; cp /etc/fstab.before-fast /etc/fstab; }

echo "== 6/6  Done. The Pi restarts now - watch the screen."
sync
sleep 3
systemctl reboot
