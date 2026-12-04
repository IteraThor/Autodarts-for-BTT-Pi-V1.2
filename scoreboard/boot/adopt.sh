#!/bin/sh
# scoreboard.service, first step (as root): a scoreboard the boot already started (init.sh) becomes part
# of this service - stopped, restarted and logged like one systemd started. start.py then keeps watch on
# it. Installed as /opt/scoreboard-splash/adopt. Never fails: without one, the service starts it normally.
# Either program: the Python one (start.py) or the Rust one (scoreboard-rs).
P=$(cat /dev/.scoreboard-early 2>/dev/null)
[ -n "$P" ] && grep -qE "start.py|scoreboard-rs" "/proc/$P/cmdline" 2>/dev/null || exit 0
grep -q scoreboard.service "/proc/$P/cgroup" 2>/dev/null && exit 0
echo "$P" > "/sys/fs/cgroup$(sed -n 's/^0:://p' /proc/self/cgroup)/cgroup.procs" 2>/dev/null || true
exit 0
