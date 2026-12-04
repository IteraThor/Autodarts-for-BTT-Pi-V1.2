#!/usr/bin/env bash
# Builds a ready-to-flash SD card image from a finished, working board.
#
# The board itself is NOT changed: its system is copied into a fresh, small image file,
# and only that copy is cleaned (account login, board link, Wi-Fi passwords, calibration,
# logs, SSH keys, machine ID ...). Autodarts is paused for a minute while it is copied.
#
# Run on the board, from this folder:   sudo bash build-image.sh [output-folder]
# Result: <output-folder>/autodarts-btt-pi-<date>.img.xz  (default folder /var/tmp/autodarts-image)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:-/var/tmp/autodarts-image}"
NAME="autodarts-btt-pi-$(date +%Y-%m-%d)"
USR=autodarts
DEFAULT_PASSWORD=autodarts          # documented in the README; SSH is off unless switched on
LEFTOVER_MB=700                     # free room in the image; it grows to the card size on first start

say() { printf '\n== %s\n' "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "please run with sudo:  sudo bash build-image.sh"
UHOME="$(getent passwd "$USR" | cut -d: -f6)"; [ -n "$UHOME" ] || die "user $USR not found"
UID_="$(id -u "$USR")"
ROOTDEV="$(findmnt -no SOURCE /)"; BOOTDEV="$(findmnt -no SOURCE /boot)"
DISK="/dev/$(lsblk -no PKNAME "$ROOTDEV")"
case "$ROOTDEV" in "${DISK}p2"|"${DISK}2") ;; *) die "unexpected disk layout: / is $ROOTDEV";; esac
case "$BOOTDEV" in "${DISK}p1"|"${DISK}1") ;; *) die "unexpected disk layout: /boot is $BOOTDEV";; esac
# The board software (scoreboard, portal, boot picture) must be installed by its updater, so boards
# from this image can update it later: only the version in use goes into the image.
SW=/opt/autodarts-btt
SW_CUR="$(readlink -f "$SW/current" 2>/dev/null || true)"
[ -n "$SW_CUR" ] && [ -f "$SW_CUR/VERSION" ] && [ "$(dirname "$SW_CUR")" = "$SW/releases" ] \
  || die "the board software is not installed with its updater ($SW/current) - install a release first"
SW_VER="$(cat "$SW_CUR/VERSION")"
# the Python parts' compiled files (the Python scoreboard is the fallback: it may never have run here)
python3 -m compileall -q "$SW_CUR/scoreboard" "$SW_CUR/wifi-portal" "$SW_CUR/updater" >/dev/null || true
IMAGE_DATE="$(date +%Y-%m-%d)"
AU="$SW_CUR/auto-update"            # Autodarts' automatic updates, from the board software in use
for f in "$AU/autodarts-auto-update" "$AU/autodarts-update.service" "$AU/autodarts-update.timer" \
         "$HERE/autodarts-ssh-on-request.service" "$UHOME/autoglow2/defaults/game_flows.json"; do
  [ -e "$f" ] || die "missing $f"
done

IMG="$OUT/$NAME.img"
WORK="$OUT/work"; R="$WORK/root"
LOOP=""; STOPPED=""

as_user() { sudo -u "$USR" XDG_RUNTIME_DIR="/run/user/$UID_" "$@"; }
restart_services() {
  [ -n "$STOPPED" ] || return 0
  as_user systemctl --user start $STOPPED || true
  STOPPED=""
}
cleanup() {
  restart_services
  for m in sys proc dev; do mountpoint -q "$R/$m" && umount -l "$R/$m" || true; done
  rm -f "$R/usr/sbin/policy-rc.d" "$WORK/.secrets" 2>/dev/null || true
  mountpoint -q "$R/boot" && umount "$R/boot" || true
  mountpoint -q "$R" && umount "$R" || true
  [ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$OUT" "$WORK"
rm -f "$IMG" "$IMG.xz" "$IMG.xz.sha256"

# ---------------------------------------------------------------- 1. empty image file
say "Creating an empty image"
SEC=$(cat "/sys/class/block/$(basename "$BOOTDEV")/start")          # bootloader lives before this
BOOTSIZE=$(cat "/sys/class/block/$(basename "$BOOTDEV")/size")
ROOTSTART=$(cat "/sys/class/block/$(basename "$ROOTDEV")/start")
USED_KB=$(df --output=used -k / | tail -1)
ROOT_MB=$(( USED_KB * 12 / 10 / 1024 + LEFTOVER_MB ))
ROOTSIZE=$(( ROOT_MB * 2048 ))
truncate -s $(( (ROOTSTART + ROOTSIZE) * 512 )) "$IMG"

# bootloader (u-boot sits in the gap before the first partition)
dd if="$DISK" of="$IMG" bs=512 count="$SEC" conv=notrunc status=none
# same partition table (same disk ID), only the system partition is smaller
sfdisk -d "$DISK" | grep -vE '^(device|first-lba|last-lba|sector-size):' \
  | sed -E "s#^(${DISK}p?2 : start= *[0-9]+, size= *)[0-9]+#\1${ROOTSIZE}#" \
  | sfdisk -q --no-reread --no-tell-kernel "$IMG"
# The image gets its own disk and filesystem IDs, so it never looks like this board's card
# (the boot script reads the disk ID at boot; fstab and armbianEnv.txt are updated below).
NEW_DISKID=$(od -An -N4 -tx4 /dev/urandom | tr -d ' \n')
sfdisk -q --disk-id "$IMG" "0x$NEW_DISKID"
LOOP=$(losetup -P --show -f "$IMG")
sleep 1

OLD_ROOT_UUID=$(blkid -s UUID -o value "$ROOTDEV"); OLD_BOOT_UUID=$(blkid -s UUID -o value "$BOOTDEV")
# Without an initramfs (touchscreen fast start) the kernel finds the system by its partition ID
# (rootdev=PARTUUID=<disk ID>-02 in armbianEnv.txt): the image's own disk ID goes in there below.
OLD_ROOT_PARTUUID=$(blkid -s PARTUUID -o value "$ROOTDEV")
NEW_ROOT_PARTUUID="$NEW_DISKID-${OLD_ROOT_PARTUUID##*-}"
[[ "$OLD_ROOT_PARTUUID" =~ ^[0-9a-f]{8}-0?2$ ]] && [[ "$NEW_DISKID" =~ ^[0-9a-f]{8}$ ]] \
  || die "unexpected partition IDs: $OLD_ROOT_PARTUUID / $NEW_DISKID"
ROOT_LABEL=$(blkid -s LABEL -o value "$ROOTDEV" || true); BOOT_LABEL=$(blkid -s LABEL -o value "$BOOTDEV" || true)
FATBITS=32; [ "$(blkid -s VERSION -o value "$BOOTDEV" || true)" = "FAT16" ] && FATBITS=16
mkfs.ext4 -q -L "${ROOT_LABEL:-armbi_root}" "${LOOP}p2"
mkfs.vfat -F "$FATBITS" -n "${BOOT_LABEL:-BOOT}" "${LOOP}p1" >/dev/null
NEW_ROOT_UUID=$(blkid -p -s UUID -o value "${LOOP}p2"); NEW_BOOT_UUID=$(blkid -p -s UUID -o value "${LOOP}p1")
[ -n "$NEW_ROOT_UUID" ] && [ -n "$NEW_BOOT_UUID" ] || die "could not read the new filesystem IDs"
mkdir -p "$R"; mount "${LOOP}p2" "$R"

# ---------------------------------------------------------------- 2. copy the system
say "Copying the system (Autodarts pauses for a moment)"
for s in autoglow2.service autodarts.service; do
  if as_user systemctl --user is-active -q "$s"; then
    as_user systemctl --user stop "$s"; STOPPED="$STOPPED $s"
  fi
done
sync

# Personal data is never copied in the first place.
H="${UHOME#/}"
rsync -aHAXx --numeric-ids \
  --exclude="/proc/*" --exclude="/sys/*" --exclude="/dev/*" --exclude="/run/*" \
  --exclude="/tmp/*" --exclude="/mnt/*" --exclude="/media/*" --exclude="/lost+found" \
  --exclude="/var/tmp/*" --exclude="/var/cache/apt/archives/*.deb" --exclude="/var/lib/apt/lists/*" \
  --exclude="/var/lib/NetworkManager/*" --exclude="/etc/NetworkManager/system-connections/*" \
  --exclude="/var/lib/dhcp/*" --exclude="/var/lib/systemd/random-seed" \
  --exclude="/var/lib/tailscale/*" --exclude="/var/lib/autodarts-wifi-portal/*" \
  --exclude="/var/lib/systemd/coredump/*" --exclude="/var/lib/sudo/*" --exclude="/var/mail/*" \
  --exclude="/var/backups/*" --exclude="/etc/shadow-" --exclude="/etc/gshadow-" \
  --exclude="/etc/ssh/ssh_host_*" --exclude="/etc/sudoers.d/90-claude-temp" \
  --exclude="/etc/sudoers.d/zz-autodarts-nopasswd" \
  --include="$SW/releases/$(basename "$SW_CUR")/***" --exclude="$SW/releases/*" --exclude="$SW/.current.new" \
  --exclude="/etc/autodarts-btt/source" --exclude="/var/lib/autodarts-btt/*" \
  --exclude="/$H/scoreboard/secrets.json*" --exclude="/$H/scoreboard/last_game.json" --exclude="/$H/scoreboard/identity.json" --exclude="/$H/scoreboard/avatar.img" --exclude="/$H/scoreboard/start-screen.bgr*" \
  --exclude="/$H/scoreboard/*.log" \
  --include="/var/log.hdd/**/" --exclude="/var/log.hdd/**" \
  --include="/var/log/**/" --exclude="/var/log/**" \
  --exclude="/root/.bash_history" --exclude="/root/.ssh/*" --exclude="/root/.cache" \
  --exclude="/$H/.ssh/*" --exclude="/$H/.bash_history" --exclude="/$H/.zsh_history" \
  --exclude="/$H/.python_history" --exclude="/$H/.lesshst" --exclude="/$H/.wget-hsts" \
  --exclude="/$H/.sudo_as_admin_successful" --exclude="/$H/.cache" \
  --exclude="/$H/.config/autodarts/*" --exclude="/$H/.local/state/autodarts/*" \
  --exclude="/$H/.config/procps" \
  --exclude="/$H/ad-backup" --exclude="/$H/autoglow" --exclude="/$H/wifi-portal" --exclude="/$H/led_*.py" \
  --exclude="/$H/build" \
  --exclude="/$H/.config/systemd/user/autoglow.service" \
  --exclude="/$H/autoglow2/secrets.json" --exclude="/$H/autoglow2/*.bak" --exclude="/$H/**/__pycache__" \
  / "$R/" || [ $? -eq 24 ]   # 24 = a file vanished while copying (normal on a running system)
mkdir -p "$R/boot"; mount "${LOOP}p1" "$R/boot"
rsync -rt --exclude="System Volume Information" /boot/ "$R/boot/"
restart_services
echo "Autodarts is running again."

# ---------------------------------------------------------------- 3. make the copy "factory new"
say "Cleaning the copy"
sed -i "s/$OLD_ROOT_UUID/$NEW_ROOT_UUID/g; s/$OLD_BOOT_UUID/$NEW_BOOT_UUID/g" "$R/etc/fstab"
sed -i "s/$OLD_ROOT_UUID/$NEW_ROOT_UUID/g; s/$OLD_ROOT_PARTUUID/$NEW_ROOT_PARTUUID/g" "$R/boot/armbianEnv.txt"
grep -q "$NEW_ROOT_UUID" "$R/etc/fstab" && grep -q "$NEW_BOOT_UUID" "$R/etc/fstab" \
  && grep -qE "^rootdev=(UUID=$NEW_ROOT_UUID|PARTUUID=$NEW_ROOT_PARTUUID)\$" "$R/boot/armbianEnv.txt" \
  || die "could not update the disk IDs in the copy"
# new identity on first start: Armbian makes new SSH keys and grows the system to the card size
: > "$R/etc/machine-id"
systemctl --root="$R" enable armbian-firstrun.service armbian-resize-filesystem.service >/dev/null 2>&1
rm -f "$R/root/.no_rootfs_resize"
sed -i '/^IMAGE_UUID=/d' "$R/etc/armbian-image-release" 2>/dev/null || true

# board software: the image's date (an update that needs a newer image says so instead of installing)
install -d -m 755 "$R/etc/autodarts-btt"
echo "$IMAGE_DATE" > "$R/etc/autodarts-btt/image"
echo "Board software $SW_VER, image date $IMAGE_DATE"

# login: one known password, SSH off (put a file named "ssh" on the BOOT partition to turn it on)
echo "$USR:$DEFAULT_PASSWORD" | chpasswd -R "$R"
passwd -R "$R" -l root >/dev/null
rm -f "$R/etc/shadow-" "$R/etc/gshadow-"
systemctl --root="$R" disable ssh.service ssh.socket >/dev/null 2>&1 || true
install -m 0644 "$HERE/autodarts-ssh-on-request.service" "$R/etc/systemd/system/"
systemctl --root="$R" enable autodarts-ssh-on-request.service >/dev/null 2>&1

# Wi-Fi: no saved networks, and the BTT boot config without the Wi-Fi password
if [ -f "$R/boot/system.cfg" ]; then
  sed -i -E "s/^(WIFI_SSID=).*/\1''/; s/^(WIFI_PASSWD=).*/\1''/" "$R/boot/system.cfg"
fi

# Autodarts: starts with a fresh config (new board identity, cameras picked automatically)
# and updates itself after start-up and every night
UH="$R$UHOME"
install -o "$UID_" -g "$UID_" -Dm 0755 "$AU/autodarts-auto-update" "$UH/.local/bin/autodarts-auto-update"
install -o "$UID_" -g "$UID_" -Dm 0644 "$AU/autodarts-update.service" "$UH/.config/systemd/user/autodarts-update.service"
install -o "$UID_" -g "$UID_" -Dm 0644 "$AU/autodarts-update.timer" "$UH/.config/systemd/user/autodarts-update.timer"
install -o "$UID_" -g "$UID_" -d "$UH/.config/systemd/user/timers.target.wants"
ln -sfn ../autodarts-update.timer "$UH/.config/systemd/user/timers.target.wants/autodarts-update.timer"
chown -h "$UID_:$UID_" "$UH/.config/systemd/user/timers.target.wants/autodarts-update.timer"

# AutoGlow LED lighting: installed but switched off, factory settings, no account
rm -f "$UH/.config/systemd/user/default.target.wants/autoglow2.service"
if [ -d "$UH/autoglow2" ]; then
  install -o "$UID_" -g "$UID_" -m 0600 "$UHOME/autoglow2/defaults/game_flows.json" "$UH/autoglow2/game_flows.json"
  python3 - "$UH/autoglow2/config.json" <<'PY'
import json, sys
p = sys.argv[1]
c = json.load(open(p))
c["board_id"] = ""
json.dump(c, open(p, "w"), indent=2)
PY
fi

# Tailscale is optional: the settings page installs it in a minute. It is never part of the image
# (this board keeps it). Removed inside the copy, with services kept from starting.
if [ -e "$R/var/lib/dpkg/info/tailscale.list" ]; then
  say "Removing Tailscale from the copy (this board keeps it)"
  printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod 0755 "$R/usr/sbin/policy-rc.d"
  mount --bind /dev "$R/dev"; mount -t proc proc "$R/proc"; mount -t sysfs sysfs "$R/sys"
  chroot "$R" env DEBIAN_FRONTEND=noninteractive apt-get -y -q purge tailscale >/dev/null
  umount "$R/sys" "$R/proc" "$R/dev"
  rm -f "$R/usr/sbin/policy-rc.d"
fi
rm -rf "$R/var/lib/tailscale" "$R/etc/apt/sources.list.d/tailscale.list" "$R/usr/share/keyrings/tailscale-archive-keyring.gpg"

# ---------------------------------------------------------------- 4. privacy check
say "Checking that nothing personal is in the image"
problems=()
[ ! -s "$R/etc/machine-id" ] || problems+=("machine ID is set")
ls "$R/etc/NetworkManager/system-connections/"* >/dev/null 2>&1 && problems+=("saved Wi-Fi networks")
for f in "$R"/etc/ssh/ssh_host_* "$UH/.ssh/authorized_keys" "$UH/.config/autodarts/config.toml" \
         "$UH/.config/autodarts/web-tokens.json" "$UH/.config/autodarts/calibration.json" "$UH/autoglow2/secrets.json" \
         "$UH/ad-backup" "$UH/.bash_history" "$R/root/.bash_history" "$R/etc/sudoers.d/90-claude-temp" \
         "$R/var/lib/tailscale" "$R/etc/shadow-" "$R/usr/bin/tailscale" "$R/var/lib/autodarts-wifi-portal/cameras.json" \
         "$UH/scoreboard/secrets.json" "$UH/scoreboard/last_game.json" "$UH/scoreboard/identity.json" "$UH/scoreboard/avatar.img" "$UH/scoreboard/start-screen.bgr" "$R/etc/sudoers.d/zz-autodarts-nopasswd"; do
  [ -e "$f" ] && problems+=("${f#"$R"}")
done
grep -qE "^WIFI_PASSWD=['\"]?[^'\"[:space:]]" "$R/boot/system.cfg" 2>/dev/null && problems+=("Wi-Fi password in /boot/system.cfg")
# board software: only the version in use, the real update address, no updater leftovers
[ -e "$R/etc/autodarts-btt/source" ] && problems+=("a test update address (/etc/autodarts-btt/source)")
[ "$(ls "$R$SW/releases")" = "$(basename "$SW_CUR")" ] || problems+=("more than one board software version in $SW/releases")
[ -n "$(ls -A "$R/var/lib/autodarts-btt" 2>/dev/null)" ] && problems+=("updater leftovers in /var/lib/autodarts-btt")
# compiled Python files must be there (the scoreboard would otherwise recompile at every start)
ls "$R"/usr/lib/python3.*/__pycache__/*.pyc >/dev/null 2>&1 || problems+=("Python's compiled files are missing")
ls "$R$SW/releases/$(basename "$SW_CUR")"/scoreboard/__pycache__/scoreboard.*.pyc >/dev/null 2>&1 \
  || problems+=("the scoreboard's compiled files are missing")
# Logs are this board's history (logins, networks, packed .gz files the search below cannot read):
# only the log folders are copied, never a log file. (/var/log is on the card once the RAM log is off.)
logs=$(find "$R/var/log" "$R/var/log.hdd" -type f 2>/dev/null | head -3 | sed "s#^$R##" | paste -sd, -)
[ -n "$logs" ] && problems+=("log files: $logs")

# This board's real secrets must appear nowhere in the copy
( umask 077; : > "$WORK/.secrets" )
{
  nmcli -t -f NAME,TYPE connection show 2>/dev/null | while IFS= read -r line; do
    [ "${line##*:}" = "802-11-wireless" ] || continue
    name="${line%:*}"; name="${name//\\:/:}"
    nmcli -s -g 802-11-wireless-security.psk connection show "$name" 2>/dev/null || true
  done
  getent shadow "$USR" | cut -d: -f2 || true
  awk '{print $2}' "$UHOME/.ssh/authorized_keys" 2>/dev/null || true
  python3 - "$UHOME/.config/autodarts/config.toml" "$UHOME/.config/autodarts/web-tokens.json" "$UHOME/autoglow2/secrets.json" \
            "$UHOME/scoreboard/secrets.json" <<'PY' || true
import json, re, sys
TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{24,}")   # keys, tokens, IDs - not URLs or words
def walk(v):
    if isinstance(v, dict):
        for x in v.values(): walk(x)
    elif isinstance(v, list):
        for x in v: walk(x)
    elif isinstance(v, str) and TOKEN.fullmatch(v) and not v.startswith("http"):
        print(v)
for p in sys.argv[1:]:
    try:
        t = open(p).read()
    except OSError:
        continue
    try:
        walk(json.loads(t))
    except ValueError:  # config.toml: the board's key and ID
        for m in re.finditer(r"^\s*(?:api_key|board_id)\s*=\s*['\"]([^'\"]{16,})", t, re.M):
            print(m.group(1))
PY
} | awk 'length($0) >= 8' | sort -u > "$WORK/.secrets"
echo "Looking for $(wc -l < "$WORK/.secrets") personal values in the copy…"
if [ -s "$WORK/.secrets" ]; then
  hits=$(grep -rIlF -f "$WORK/.secrets" "$R" 2>/dev/null | head -5 || true)
  [ -n "$hits" ] && problems+=("personal data inside: $(echo "$hits" | sed "s#^$R##" | paste -sd, -)")
fi
rm -f "$WORK/.secrets"
if [ ${#problems[@]} -gt 0 ]; then
  printf '  - %s\n' "${problems[@]}"
  die "the image is NOT clean, so it was not compressed. Nothing was published."
fi
echo "Clean: no passwords, sign-ins, keys or board IDs found."

# ---------------------------------------------------------------- 5. finish
say "Finishing (overwriting free space so nothing deleted can be recovered)"
for d in "$R" "$R/boot"; do
  mountpoint -q "$d" && [ "$(findmnt -no SOURCE "$d")" != "$ROOTDEV" ] || die "$d is not the image - stopping"
  dd if=/dev/zero of="$d/zero.fill" bs=4M status=none 2>/dev/null || true
  rm -f "$d/zero.fill"
done
sync
umount "$R/boot"; umount "$R"
e2fsck -fy "${LOOP}p2" >/dev/null || true
losetup -d "$LOOP"; LOOP=""

say "Compressing (takes a while)"
xz -T0 --memlimit-compress=40% -6 "$IMG"
( cd "$OUT" && sha256sum "$NAME.img.xz" > "$NAME.img.xz.sha256" )
rmdir "$R" "$WORK" 2>/dev/null || true

say "Done"
ls -lh "$IMG.xz"
echo "Flash it with Raspberry Pi Imager or balenaEtcher. Login on the board: $USR / $DEFAULT_PASSWORD"
