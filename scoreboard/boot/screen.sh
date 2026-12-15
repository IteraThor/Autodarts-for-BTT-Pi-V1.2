#!/bin/sh
# Scoreboard: is a screen connected? Exit 0 = yes (touchscreen mode), 1 = no (headless board).
# Installed as /opt/scoreboard-splash/screen. Used at boot by scoreboard.service and
# scoreboard-splash.service (ExecCondition: without a screen they are skipped, not failed).
for s in /sys/class/drm/card*-HDMI-A-*/status; do
  [ "$(cat "$s" 2>/dev/null)" = connected ] && exit 0
done
# Booted with a screen, the screen memory (/dev/fb0) exists and stays: a scoreboard restart after a
# crash still starts even if the cable wobbles right then. Booted without a screen there is none.
[ -e /dev/fb0 ] && exit 0
exit 1
