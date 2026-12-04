#!/bin/sh
# Prints how long this boot took, step by step:  sh ~/scoreboard/boot/boot-times.sh
at() { systemctl show "$1" -p "$2" --value | awk '{printf "%5.1f s", $1/1e6}'; }
log() { journalctl -b --no-pager -o short-monotonic "$@" 2>/dev/null; }
if [ "$(systemctl show scoreboard-splash -p Result --value)" = exec-condition ]; then
  echo "Boot picture         -  (no screen at boot: headless mode)"
else
  echo "Boot picture         ~0.8 s (start script)"
fi
echo "Scoreboard picture   $(log -u scoreboard | grep -m1 'First picture' | sed 's/.*First picture \([0-9.]*\) s.*/\1 s/')"
[ -r /run/scoreboard-preload.txt ] && awk '{n=$1; sub(/\.list$/,"",n); printf "Read ahead: %-9s done %5.1f s\n", substr(n,9)==""?"picture":substr(n,9), $2}' /run/scoreboard-preload.txt
echo "Network service up   $(at NetworkManager ActiveEnterTimestampMonotonic)"
echo "Wi-Fi connected      $(log -u wpa_supplicant | grep -m1 CTRL-EVENT-CONNECTED | awk -F'[][]' '{printf "%5.1f s", $2}')"
echo "Wi-Fi address        $(log -u NetworkManager | grep -m1 'dhcp4 (wlan0): state changed new lease' | awk -F'[][]' '{printf "%5.1f s", $2}')"
echo "Scoreboard online    $(log -u scoreboard | grep -m1 -E 'Board |online|Connected' | awk -F'[][]' '{printf "%5.1f s", $2}')"
echo "Autodarts connected  $(log --user-unit autodarts | grep -m1 'cloud.connected' | awk -F'[][]' '{printf "%5.1f s", $2}')"
echo "System fully started $(systemd-analyze 2>/dev/null | head -1 | sed 's/.*= //')"
