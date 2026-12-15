#!/bin/sh
# Scoreboard: shows the boot picture right after Linux starts, then hands over to the normal start
# (systemd). Used as the kernel's init= (see /boot/armbianEnv.txt). Keep this tiny: if it could not
# run, the Pi would not start - the fix is to remove "init=..." from armbianEnv.txt on the SD card.
# The scoreboard's last start screen (saved by it, the clock left empty) instead of the logo: the board
# looks ready at once. Only a plain file of exactly the logo's size (never a link: this runs as root).
P=/opt/scoreboard-splash/splash.bgr
S=/home/autodarts/scoreboard/start-screen.bgr
if [ -f "$S" ] && [ ! -L "$S" ] && [ "$(/usr/bin/stat -c %s "$S" 2>/dev/null)" = "$(/usr/bin/stat -c %s "$P" 2>/dev/null)" ]; then
  P=$S
fi
if [ -e /dev/fb0 ] && [ -r "$P" ]; then
  /usr/bin/cat "$P" > /dev/fb0 2>/dev/null
  # the scoreboard may use the screen at once (udev would allow it only ~2 s later)
  /usr/bin/chgrp video /dev/fb0 2>/dev/null && /usr/bin/chmod 660 /dev/fb0 2>/dev/null
fi
# The scoreboard itself, right now: it would otherwise wait ~3 s for systemd. Its own user, settings and
# priority as in scoreboard.service, which takes it over later (adopt.sh). Only with a screen; never with
# /opt/scoreboard-splash/no-early-start. The touch panel: usable as soon as it appears (udev: ~5 s in).
# run picks the program (the fast Rust one, or the Python one); an older install without it: Python.
SB=/opt/autodarts-btt/current/scoreboard/start.py
RUN="/bin/sh /opt/scoreboard-splash/run"
[ -r /opt/scoreboard-splash/run ] || RUN="/usr/bin/python3 $SB"
if [ -e /dev/fb0 ] && [ -r "$SB" ] && [ ! -e /opt/scoreboard-splash/no-early-start ]; then
  ( cd /home/autodarts/scoreboard && exec /usr/bin/env -i HOME=/home/autodarts LANG=en_US.UTF-8 \
      PATH=/usr/local/bin:/usr/bin:/bin PYTHONUNBUFFERED=1 SCOREBOARD_DATA=/home/autodarts/scoreboard \
      SCOREBOARD_EARLY=1 /usr/bin/nice -n -5 /usr/bin/setpriv --reuid=autodarts --regid=autodarts \
      --init-groups $RUN ) < /dev/null > /dev/kmsg 2>&1 &
  echo $! > /dev/.scoreboard-early
  ( i=0
    while [ $i -lt 100 ]; do
      for e in /dev/input/event*; do [ -e "$e" ] && /usr/bin/chgrp input "$e" && /usr/bin/chmod 660 "$e"; done
      /usr/bin/sleep 0.05; i=$((i+1))
    done ) < /dev/null > /dev/null 2>&1 &
fi
# read what the scoreboard needs into memory now, while the SD card is still quiet (see preload.py)
if [ -r /opt/scoreboard-splash/preload.list ]; then
  /usr/bin/python3 -I -S /opt/scoreboard-splash/preload.py < /dev/null > /dev/null 2>&1 &
fi
# Wi-Fi chip: its clock driver and the Wi-Fi driver are modules that the device manager would load
# only ~5-9 s into the boot. Load them as soon as systemd has mounted /sys (a moment after this script).
( i=0
  while [ ! -d /sys/module ] && [ $i -lt 150 ]; do /usr/bin/sleep 0.02; i=$((i+1)); done
  /usr/sbin/modprobe -a pwm_sunxi_enhance clk_pwm 8189fs ) < /dev/null > /dev/null 2>&1 &
exec /sbin/init "$@"
