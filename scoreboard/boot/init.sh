#!/bin/sh
# Scoreboard: shows the boot picture right after Linux starts, then hands over to the normal start
# (systemd). Used as the kernel's init= (see /boot/armbianEnv.txt). Keep this tiny: if it could not
# run, the Pi would not start - the fix is to remove "init=..." from armbianEnv.txt on the SD card.
if [ -e /dev/fb0 ] && [ -r /opt/scoreboard-splash/splash.bgr ]; then
  /usr/bin/cat /opt/scoreboard-splash/splash.bgr > /dev/fb0 2>/dev/null
  # the scoreboard may use the screen at once (udev would allow it only ~2 s later)
  /usr/bin/chgrp video /dev/fb0 2>/dev/null && /usr/bin/chmod 660 /dev/fb0 2>/dev/null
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
