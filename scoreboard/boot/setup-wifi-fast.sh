#!/bin/bash
# Wi-Fi up sooner after boot. Run with: sudo bash ~/scoreboard/boot/setup-wifi-fast.sh
# Backups end in .before-fast
set -e

echo "== 1/5  BTT's Wi-Fi script only when a Wi-Fi name is set in /boot/system.cfg ..."
F=/boot/scripts/btt_init.sh
[ -f "$F.before-fast" ] || cp "$F" "$F.before-fast"
if grep -q '^\./connect_wifi\.sh &' "$F"; then
  G=$(cat <<'LINE'
grep -qE "^WIFI_SSID=[\"']?[^\"'[:space:]]" /boot/system.cfg && ./connect_wifi.sh &
LINE
)
  G="$G" awk '/^\.\/connect_wifi\.sh &/ {print "# scoreboard: only when system.cfg has a Wi-Fi name (an empty one disturbs the connection)"; print ENVIRON["G"]; next} {print}' "$F" > /tmp/btt_init.new
  cat /tmp/btt_init.new > "$F"; rm -f /tmp/btt_init.new
fi
grep -n "connect_wifi" "$F"

echo "== 2/5  Logs in memory without the slow copy at start ..."
[ -f /etc/default/armbian-ramlog.before-fast ] || cp /etc/default/armbian-ramlog /etc/default/armbian-ramlog.before-fast
sed -i 's/^ENABLED=.*/ENABLED=false/' /etc/default/armbian-ramlog
systemctl disable armbian-ramlog.service >/dev/null 2>&1 || true
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/scoreboard.conf <<'CONF'
# Logs stay in memory (no SD card writes); they start fresh at every boot
[Journal]
Storage=volatile
RuntimeMaxUse=30M
CONF

echo "== 3/5  Off: unused CAN-bus network start (networking.service) ..."
systemctl disable networking.service >/dev/null 2>&1 || true

echo "== 4/5  Ethernet left alone (switching it on blocks all networking ~3 s) ..."
cat > /etc/NetworkManager/conf.d/zz-30-scoreboard-no-ethernet.conf <<'CONF'
# Scoreboard fast start: the Ethernet port is not used (Wi-Fi only). Switching it on blocks all
# networking for about 3 s while it searches for its chip. Delete this file to use Ethernet again.
[keyfile]
unmanaged-devices=interface-name:eth0
CONF

echo "== 5/5  Wi-Fi: no extra address check after DHCP, no router push-button (WPS) try ..."
for c in $(nmcli -t -f UUID,TYPE c show | awk -F: '$2=="802-11-wireless"{print $1}'); do
  nmcli c modify "$c" ipv4.dad-timeout 0 && echo "   $(nmcli -g connection.id c show "$c")"
  [ -n "$(nmcli -g 802-11-wireless-security.key-mgmt c show "$c")" ] && nmcli c modify "$c" 802-11-wireless-security.wps-method disabled
done
echo "Done."
