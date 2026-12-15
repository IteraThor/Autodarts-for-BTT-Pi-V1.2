#!/bin/sh
# Takes the text console off the screen, so nothing draws over the boot picture
# (the picture itself is already shown by init.sh, splash.py adds the loading bar).
for v in /sys/class/vtconsole/vtcon*; do
  grep -q "frame buffer" "$v/name" 2>/dev/null && echo 0 > "$v/bind" 2>/dev/null
done
exit 0
