#!/bin/bash
# Checks a built image the way a new board would start it: unpacks the newest image (needs ~5 GB free
# in /var/tmp for a moment), opens it read-only and checks start-up, board software and privacy.
# Run on the board after build-image.sh:   sudo bash check-image.sh [image-folder]
set -u
[ "$(id -u)" -eq 0 ] || { echo "please run with sudo"; exit 1; }
DIR="${1:-/var/tmp/autodarts-image}"
XZ=$(ls -t $DIR/autodarts-btt-pi-*.img.xz | head -1)
CHK=/var/tmp/check.img; M=/mnt/imgcheck
H=/home/autodarts
ok=0; bad=0
pass() { printf '  ok   %s\n' "$*"; ok=$((ok+1)); }
fail() { printf '  FAIL %s\n' "$*"; bad=$((bad+1)); }
t() { local what="$1"; shift; if "$@" >/dev/null 2>&1; then pass "$what"; else fail "$what"; fi; }
cleanup() { umount $M/boot 2>/dev/null; umount $M 2>/dev/null; [ -n "${LOOP:-}" ] && losetup -d $LOOP; rm -f $CHK; rmdir $M 2>/dev/null; }
trap cleanup EXIT

echo "Image: $(basename $XZ)  ($(du -h $XZ | cut -f1))"
( cd $DIR && sha256sum -c --quiet "$(basename $XZ).sha256" ) && pass "checksum file matches" || fail "checksum"
xz -dc "$XZ" > $CHK || { fail "unpacking"; exit 1; }
echo "Unpacked: $(du -h $CHK | cut -f1)"
LOOP=$(losetup -P -r --show -f $CHK); sleep 1
mkdir -p $M; mount -o ro ${LOOP}p2 $M && mount -o ro ${LOOP}p1 $M/boot || { fail "mounting"; exit 1; }

echo "Start-up:"
DISKID=$(sfdisk --disk-id $CHK | sed 's/^0x//')
OWN=$(sfdisk --disk-id "/dev/$(lsblk -no PKNAME "$(findmnt -no SOURCE /)")" | sed 's/^0x//')
PU=$(blkid -s PARTUUID -o value ${LOOP}p2); RU=$(blkid -s UUID -o value ${LOOP}p2); BU=$(blkid -s UUID -o value ${LOOP}p1)
t "image has its own disk ID (not this board's)" test "$DISKID" != "$OWN"
t "armbianEnv rootdev points at the image's system partition" grep -qxE "rootdev=(PARTUUID=$PU|UUID=$RU)" $M/boot/armbianEnv.txt
t "fstab has the image's system partition" grep -q "$RU" $M/etc/fstab
t "fstab has the image's boot partition" grep -q "$BU" $M/etc/fstab
t "boot script present" test -s $M/boot/boot.scr
t "packed kernel is the same kernel" sh -c "gzip -dc $M/boot/Image.gz | cmp -s - $M/boot/Image"
t "fast-start init present" test -x $M/opt/scoreboard-splash/init
t "early scoreboard hand-over present" test -x $M/opt/scoreboard-splash/adopt
t "SD card tidy switched on" test -L $M/etc/systemd/system/timers.target.wants/scoreboard-sd-tidy.timer
t "update count moved out of the boot" test ! -e $M/etc/cron.d/armbian-updates
t "screen check present" test -x $M/opt/scoreboard-splash/screen
t "screen check is a valid script" sh -n $M/opt/scoreboard-splash/screen
t "scoreboard service skips itself without a screen" grep -q "^ExecCondition=/bin/sh /opt/scoreboard-splash/screen" $M/etc/systemd/system/scoreboard.service
t "boot picture service skips itself without a screen" grep -q "^ExecCondition=/bin/sh /opt/scoreboard-splash/screen" $M/etc/systemd/system/scoreboard-splash.service
t "no old hotplug pieces" sh -c "! ls $M/etc/udev/rules.d/91-scoreboard-screen.rules $M/etc/systemd/system/scoreboard-screen.service 2>/dev/null | grep -q ."
t "scoreboard enabled" sh -c "ls $M/etc/systemd/system/*.wants/scoreboard.service"
t "first-start setup enabled (new SSH keys)" sh -c "ls $M/etc/systemd/system/*.wants/armbian-firstrun.service"
t "card grows to full size on first start" sh -c "ls $M/etc/systemd/system/*.wants/armbian-resize-filesystem.service"
t "Wi-Fi setup portal enabled" sh -c "ls $M/etc/systemd/system/*.wants/autodarts-wifi-portal.service"
t "user services start at boot (linger)" test -e $M/var/lib/systemd/linger/autodarts
t "Autodarts enabled" sh -c "ls $M$H/.config/systemd/user/*.wants/autodarts.service"
t "Autodarts auto-update timer enabled" test -L $M$H/.config/systemd/user/timers.target.wants/autodarts-update.timer
linux_script() { head -1 "$1" | grep -q '^#!' && ! grep -q $'\r' "$1"; }
t "auto-update script is a Linux script" linux_script $M$H/.local/bin/autodarts-auto-update
t "LED lighting installed but off" sh -c "test -d $M$H/autoglow2 && ! test -e $M$H/.config/systemd/user/default.target.wants/autoglow2.service"

echo "Board software:"
SWC=$M/opt/autodarts-btt/current; CUR=$(readlink $SWC)
t "installed by the updater (current -> releases/<version>)" sh -c "echo '$CUR' | grep -qE '^releases/[0-9][0-9A-Za-z.+-]*$' && test -f $SWC/VERSION"
echo "       version $(cat $SWC/VERSION 2>/dev/null), image date $(cat $M/etc/autodarts-btt/image 2>/dev/null)"
t "only that version in the image" test "$(ls $M/opt/autodarts-btt/releases)" = "${CUR#releases/}"
t "image date recorded" grep -qxE "20[0-9]{2}-[01][0-9]-[0-3][0-9]" $M/etc/autodarts-btt/image
t "real update address (no test address)" test ! -e $M/etc/autodarts-btt/source
t "no update history" sh -c "! ls -A $M/var/lib/autodarts-btt 2>/dev/null | grep -q ."
t "scoreboard program, fonts and wheel present" sh -c "test -s $SWC/scoreboard/scoreboard.py && ls $SWC/scoreboard/fonts/*.otf && grep -q 'def draw_wheel' $SWC/scoreboard/scoreboard.py"
t "scoreboard starts through run (Rust, or Python)" grep -q "^ExecStart=/bin/sh /opt/scoreboard-splash/run" $M/etc/systemd/system/scoreboard.service
t "program chooser present" sh -c "test -x $M/opt/scoreboard-splash/run && sh -n $M/opt/scoreboard-splash/run && grep -q scoreboard-rs/scoreboard $M/opt/scoreboard-splash/run && grep -q /opt/autodarts-btt/current $M/opt/scoreboard-splash/run"
t "Rust scoreboard present, for the board" sh -c "test -x $SWC/scoreboard-rs/scoreboard && head -c 20 $SWC/scoreboard-rs/scoreboard | od -An -tx1 | tr -d ' \\n' | grep -q '^7f454c46020101.*b700\$'"
t "Python scoreboard kept as the fallback" test -s $SWC/scoreboard/start.py
t "scoreboard keeps its settings in ~/scoreboard" grep -q "SCOREBOARD_DATA=$H/scoreboard" $M/etc/systemd/system/scoreboard.service
t "no old program files in ~/scoreboard" sh -c "! ls $M$H/scoreboard/scoreboard.py $M$H/scoreboard/sb 2>/dev/null | grep -q ."
t "settings page runs from the updater's folder" grep -q "/opt/autodarts-btt/current/wifi-portal/portal.py" $M/etc/systemd/system/autodarts-wifi-portal.service.d/board-software.conf
t "fast-start lists point at the updater's folder" sh -c "grep -q /opt/autodarts-btt/current/scoreboard/ $M/opt/scoreboard-splash/preload.list && ! grep -q $H/scoreboard/ $M/opt/scoreboard-splash/preload*.list"
preload_complete() {   # every file the boot reads ahead for the first picture is in the image
  local f miss=0
  for f in $(awk '{print $3}' "$M/opt/scoreboard-splash/preload.list" | sort -u); do
    [ -e "$M$f" ] || { echo "       missing: $f"; miss=1; }
  done
  return $miss
}
if preload_complete; then pass "every file in the fast-start list is in the image"; else fail "files of the fast-start list missing"; fi
t "Python's compiled files present" sh -c "ls $M/usr/lib/python3.*/__pycache__/*.pyc"
t "scoreboard's compiled files present" sh -c "ls $SWC/scoreboard/__pycache__/scoreboard.*.pyc $SWC/scoreboard/sb/__pycache__/*.pyc"
t "daily update check enabled" sh -c "ls $M/etc/systemd/system/timers.target.wants/autodarts-btt-check.timer"
t "Update buttons may start the updater" sh -c "visudo -cqf $M/etc/sudoers.d/autodarts-btt-update && grep -q 'autodarts-btt-install.service' $M/etc/sudoers.d/autodarts-btt-update"
held() { awk -v RS= -v p="$1" 'index($0, "Package: " p) == 1 && /\nStatus: hold ok installed/' "$M/var/lib/dpkg/status" | grep -q .; }
t "kernel held back from system updates" held linux-image-
t "boot loader held back from system updates" held linux-u-boot-
t "SSH off, switched on by an 'ssh' file" sh -c "! ls $M/etc/systemd/system/*.wants/ssh.service 2>/dev/null | grep -q . && ls $M/etc/systemd/system/*.wants/autodarts-ssh-on-request.service"

echo "Nothing personal:"
t "machine ID empty" test ! -s $M/etc/machine-id
t "no saved Wi-Fi networks" sh -c "! ls $M/etc/NetworkManager/system-connections/* 2>/dev/null | grep -q ."
no_wifi_pw() { ! grep -qE "^WIFI_PASSWD=['\"]?[^'\"[:space:]]" "$1"; }
t "no Wi-Fi password in boot config" no_wifi_pw $M/boot/system.cfg
t "no SSH host keys" sh -c "! ls $M/etc/ssh/ssh_host_* 2>/dev/null | grep -q ."
t "no SSH login keys" sh -c "! ls $M$H/.ssh/* $M/root/.ssh/* 2>/dev/null | grep -q ."
t "no password-free admin rule" test ! -e $M/etc/sudoers.d/zz-autodarts-nopasswd
t "no Autodarts sign-in/board link" sh -c "! ls $M$H/.config/autodarts/* 2>/dev/null | grep -q ."
t "no scoreboard sign-in, account, last game or logs" sh -c "! ls $M$H/scoreboard/secrets.json* $M$H/scoreboard/identity.json $M$H/scoreboard/avatar.img $M$H/scoreboard/start-screen.bgr* $M$H/scoreboard/last_game.json $M$H/scoreboard/*.log 2>/dev/null | grep -q ."
t "no LED lighting sign-in" test ! -e $M$H/autoglow2/secrets.json
t "no one-time setup scripts or backups in the scoreboard folder" sh -c "! ls $M$H/scoreboard/setup-*.sh $M$H/scoreboard/*.before-* 2>/dev/null | grep -q ."
t "no build folder" test ! -e $M$H/build
t "no log files" sh -c "! find $M/var/log $M/var/log.hdd -type f 2>/dev/null | grep -q ."
t "no shell history" sh -c "! ls $M$H/.bash_history $M$H/.zsh_history $M/root/.bash_history 2>/dev/null | grep -q ."
t "no Tailscale" sh -c "! test -e $M/usr/bin/tailscale && ! test -e $M/var/lib/tailscale"
t "root login locked" sh -c "grep '^root:' $M/etc/shadow | cut -d: -f2 | grep -q '^!'"

echo "Size: system uses $(df -h --output=used $M | tail -1 | tr -d ' ') of $(df -h --output=size $M | tail -1 | tr -d ' ') in the image (grows to the card on first start)"
echo "RESULT: $ok passed, $bad failed"
