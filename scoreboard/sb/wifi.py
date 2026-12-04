"""Network link for the top bar: Wi-Fi signal strength, a cable, or nothing.

Checked every few seconds in a small background thread. On the Pi it reads /proc/net/wireless (no
extra programs); on Windows (development) it asks netsh."""
import re
import socket
import subprocess
import sys
import threading
import time
from typing import Tuple

POLL = 10.0  # seconds

state: Tuple[str, int] = ("unknown", 0)  # until the first reading; ("wifi", 0-100) | ("wired", 0) | ("none", 0)


def _has_route() -> bool:
    """Is there a network at all? (No packet is sent: a UDP 'connect' only picks the local address.)"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return not s.getsockname()[0].startswith(("127.", "0."))
    except OSError:
        return False


def _linux() -> Tuple[str, int]:
    try:
        with open("/proc/net/wireless") as f:
            lines = f.read().splitlines()[2:]
        for line in lines:
            parts = line.split()
            if len(parts) > 2:
                link = float(parts[2].rstrip("."))  # quality out of 70
                if link > 0:
                    return "wifi", max(1, min(100, int(link * 100 / 70)))
    except (OSError, ValueError):
        pass
    return ("wired", 0) if _has_route() else ("none", 0)


def _windows() -> Tuple[str, int]:
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        m = re.search(r"^\s*Signal\s*:\s*(\d+)\s*%", out, re.M)
        if m:
            return "wifi", int(m.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    return ("wired", 0) if _has_route() else ("none", 0)


def _loop() -> None:
    global state
    read = _windows if sys.platform == "win32" else _linux
    while True:
        state = read()
        time.sleep(2.0 if state[0] == "none" else POLL)  # look often while there is no network (boot)


def start() -> None:
    threading.Thread(target=_loop, name="wifi", daemon=True).start()
