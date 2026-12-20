#!/bin/sh
# Starts the scoreboard program (scoreboard.service, and the boot's early start in init.sh). Installed
# as /opt/scoreboard-splash/run. The fast one (Rust, scoreboard-rs) when it is there; the Python one when
# it is not, when ~/scoreboard/use-python exists, or when the scoreboard stopped by itself 3 times in
# the last 2 minutes (counted by scoreboard.service in /dev/.scoreboard-fails, until the next boot).
C=/opt/autodarts-btt/current
RS=$C/scoreboard-rs/scoreboard
if [ -x "$RS" ] && [ ! -e /home/autodarts/scoreboard/use-python ]; then
  n=0
  if [ -s /dev/.scoreboard-fails ] && read -r now rest < /proc/uptime; then
    now=${now%.*}
    for t in $(cat /dev/.scoreboard-fails); do
      [ $((now - t)) -lt 120 ] && n=$((n + 1))
    done
  fi
  [ $n -lt 3 ] && SCOREBOARD_FONTS=$C/scoreboard/fonts exec "$RS"
  echo "The scoreboard stopped by itself $n times: the Python version starts instead"
fi
exec /usr/bin/python3 "$C/scoreboard/start.py"
