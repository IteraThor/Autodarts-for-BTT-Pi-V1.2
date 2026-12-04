#!/bin/sh
# The Wi-Fi router ignores address requests (DHCP) that come within ~0.4 s after the Wi-Fi connects;
# NetworkManager asks at once and then waits 2-3 s before asking again. Holding only the Pi's own DHCP
# requests back 0.5 s gets the address in ~0.6 s instead of ~3 s. Other traffic is not touched.
# Run by udev when the Wi-Fi appears (90-scoreboard-dhcp-delay.rules). Undo: delete that rule.
dev=${1:-wlan0}
tc=/usr/sbin/tc
$tc qdisc del dev "$dev" root 2>/dev/null
$tc qdisc add dev "$dev" root handle 1: prio bands 4 priomap 1 2 2 2 1 2 0 0 1 1 1 1 1 1 1 1 || exit 0
$tc qdisc add dev "$dev" parent 1:4 handle 40: netem delay 500ms
$tc filter add dev "$dev" parent 1: protocol ip prio 1 u32 \
  match ip protocol 17 0xff match ip dport 67 0xffff flowid 1:4
exit 0
