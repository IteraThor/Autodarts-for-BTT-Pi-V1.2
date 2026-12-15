"""The device's Wi-Fi and clock, for the settings screen.

On the Pi: NetworkManager (nmcli) and systemd (timedatectl / timesyncd / chrony).
On Windows (development only): netsh and w32tm.

Everything here can take seconds, so the screen calls run() and gets the result back later; the screen
never waits. Changing the network or the clock may need admin rights: on the Pi a sudoers rule is
installed with the scoreboard, and the commands are tried with "sudo -n" (never asks for a password)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

WIN = sys.platform == "win32"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Status:
    """What the settings screen shows; version goes up when something changes."""

    def __init__(self) -> None:
        self.version = 0
        self.busy = ""                               # "scan", "connect", "disconnect", "time"
        self.networks: List[Dict] = []               # [{"ssid", "signal", "secure", "known", "active"}]
        self.wifi_error = ""
        self.clock_offset: Optional[float] = None    # seconds the clock is ahead (+) or behind (-)
        self.message: Optional[Tuple[str, bool]] = None

    def changed(self, **kw) -> None:
        self.__dict__.update(kw)
        self.version += 1


status = Status()


def _cmd(args: List[str], timeout: float = 20) -> Tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW,
                           encoding="utf-8" if not WIN else None, errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _admin(args: List[str], timeout: float = 20) -> Tuple[int, str]:
    """Run as is; on the Pi retry with sudo -n when refused."""
    code, out = _cmd(args, timeout)
    if code != 0 and not WIN and os.geteuid() != 0:
        code2, out2 = _cmd(["sudo", "-n"] + args, timeout)
        if code2 == 0 or "password" not in out2.lower():
            return code2, out2
    return code, out


def _no_wps() -> None:
    """The network just joined: no router push-button (WPS) try before each connect, about a second sooner
    at every start. Its password is saved anyway; open networks have nothing to change (the call fails)."""
    code, name = _cmd(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", "wlan0"], 10)
    if code == 0 and name.strip():
        _admin(["nmcli", "connection", "modify", "id", name.strip(), "802-11-wireless-security.wps-method",
                "disabled"], 10)


def power(action: str) -> Tuple[str, bool]:
    """Restart ("reboot") or switch off ("poweroff") the Pi. Never on Windows."""
    if WIN or action not in ("reboot", "poweroff"):
        return "Only on the Pi", False
    code, out = _admin(["systemctl", action], 20)
    if code != 0:
        low = out.lower()
        return ("Not allowed yet - run setup-power.sh on the Pi" if "password" in low or "denied" in low
                else f"Failed: {out.strip()[:80]}"), False
    return "", True


def run(job: Callable[[], Tuple[str, bool]], busy: str) -> None:
    """Do job in the background; its (message, ok) is shown when done."""
    if status.busy:
        return
    status.changed(busy=busy)

    def go() -> None:
        try:
            msg = job()
        except Exception as e:  # keep the screen alive whatever the system says
            msg = (f"Failed: {e}", False)
        status.changed(busy="", message=msg if msg[0] else None)
    threading.Thread(target=go, name=busy, daemon=True).start()


# --- Wi-Fi ----------------------------------------------------------------------------------------
# The board's Wi-Fi setup portal (autodarts-wifi-portal) opens its own Wi-Fi "Autodarts-Setup" when the
# board has had no network for a minute. While it is open the Pi is a hotspot: it can neither search for
# networks nor join one. So while the Wi-Fi settings are open on the touchscreen, this file says so
# (the portal keeps its setup Wi-Fi closed while the file is fresh) and a setup Wi-Fi already open is closed.
PORTAL_HOLD = "/dev/shm/scoreboard-wifi"
SETUP_WIFI = "autodarts-setup"          # the portal's NetworkManager connection


def _nm_split(line: str) -> List[str]:
    """nmcli -t fields are ':'-separated with '\\:' inside values."""
    return [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]


def hold_portal() -> None:
    """Tell the setup portal that the touchscreen is handling the Wi-Fi right now (cheap: call often)."""
    if WIN:
        return
    try:
        with open(PORTAL_HOLD, "w") as f:
            f.write(str(int(time.time())))
    except OSError:
        pass


def _close_setup_wifi() -> None:
    hold_portal()
    _, active = _cmd(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"])
    if any(_nm_split(line)[0] == SETUP_WIFI for line in active.splitlines()):
        _admin(["nmcli", "connection", "down", "id", SETUP_WIFI], 20)
        time.sleep(2)  # the Wi-Fi chip needs a moment before it can search again


def scan() -> Tuple[str, bool]:
    nets: Dict[str, Dict] = {}
    if not WIN:
        _close_setup_wifi()
    if WIN:
        code, out = _cmd(["netsh", "wlan", "show", "networks", "mode=bssid"])
        if code != 0 or "SSID" not in out:
            status.changed(networks=[], wifi_error="No Wi-Fi adapter")
            return "", True
        _, cur = _cmd(["netsh", "wlan", "show", "interfaces"])
        m = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", cur, re.M)
        active = m.group(1) if m else ""
        _, prof = _cmd(["netsh", "wlan", "show", "profiles"])
        known = {x.strip() for x in re.findall(r"^\s*\S.*?(?:Profile|Profil)[^:]*:\s*(.+)$", prof, re.M)}
        for block in re.split(r"^SSID \d+\s*:", out, flags=re.M)[1:]:
            ssid = block.splitlines()[0].strip()
            sig = re.search(r"Signal\s*:\s*(\d+)\s*%", block)
            open_ = re.search(r"(?:Authentication|Authentifizierung)\s*:\s*(Open|Offen)", block)
            if ssid:
                nets[ssid] = {"ssid": ssid, "signal": int(sig.group(1)) if sig else 0, "secure": not open_,
                              "known": ssid in known, "active": ssid == active}
    else:
        code, out = _cmd(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list",
                          "--rescan", "yes"], 30)
        if code != 0:
            status.changed(networks=[], wifi_error="No Wi-Fi adapter" if "not found" in out.lower() else out[:60])
            return "", True
        _, conns = _cmd(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
        known = {_nm_split(l)[0] for l in conns.splitlines() if "wireless" in l}
        for line in out.splitlines():
            f = _nm_split(line)
            if len(f) < 4 or not f[1]:
                continue
            n = {"ssid": f[1], "signal": int(f[2] or 0), "secure": f[3] not in ("", "--"),
                 "known": f[1] in known, "active": f[0] == "*"}
            if f[1] not in nets or n["signal"] > nets[f[1]]["signal"] or n["active"]:
                nets[f[1]] = n
    ordered = sorted(nets.values(), key=lambda n: (not n["active"], -n["signal"]))
    status.changed(networks=ordered, wifi_error="")
    return "", True


def _win_profile(ssid: str, password: str) -> str:
    from xml.sax.saxutils import escape
    sec = (f"<security><authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption>"
           f"<useOneX>false</useOneX></authEncryption><sharedKey><keyType>passPhrase</keyType>"
           f"<protected>false</protected><keyMaterial>{escape(password)}</keyMaterial></sharedKey></security>"
           if password else "<security><authEncryption><authentication>open</authentication>"
                            "<encryption>none</encryption><useOneX>false</useOneX></authEncryption></security>")
    return (f'<?xml version="1.0"?><WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
            f"<name>{escape(ssid)}</name><SSIDConfig><SSID><name>{escape(ssid)}</name></SSID></SSIDConfig>"
            f"<connectionType>ESS</connectionType><connectionMode>auto</connectionMode>"
            f"<MSM>{sec}</MSM></WLANProfile>")


def connect(ssid: str, password: Optional[str] = None) -> Tuple[str, bool]:
    if WIN:
        if password is not None:
            path = os.path.join(tempfile.gettempdir(), "scoreboard-wifi.xml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(_win_profile(ssid, password))
            try:
                _cmd(["netsh", "wlan", "add", "profile", f"filename={path}", "user=current"])
            finally:
                os.remove(path)  # it holds the password
        code, out = _cmd(["netsh", "wlan", "connect", f"name={ssid}"])
    else:
        _close_setup_wifi()
        if password is None:
            code, out = _admin(["nmcli", "connection", "up", "id", ssid], 40)
            if code != 0:  # not saved yet, or an open network
                code, out = _admin(["nmcli", "dev", "wifi", "connect", ssid], 40)
        else:
            code, out = _admin(["nmcli", "dev", "wifi", "connect", ssid, "password", password], 40)
    scan()
    if code == 0:
        _no_wps()
        return f"Connected to {ssid}", True
    low = out.lower()
    if "secrets were required" in low or "password" in low or "802-1x" in low:
        return "Wrong password", False
    if "not authorized" in low or "permission" in low or "insufficient" in low:
        return "Not allowed to change Wi-Fi", False
    return f"Could not connect to {ssid}", False


def disconnect() -> Tuple[str, bool]:
    if WIN:
        code, out = _cmd(["netsh", "wlan", "disconnect"])
    else:
        _, devs = _cmd(["nmcli", "-t", "-f", "DEVICE,TYPE", "dev"])
        dev = next((_nm_split(l)[0] for l in devs.splitlines() if _nm_split(l)[-1] == "wifi"), "wlan0")
        code, out = _admin(["nmcli", "dev", "disconnect", dev])
    scan()
    return ("Wi-Fi disconnected", True) if code == 0 else ("Could not disconnect", False)


def forget(ssid: str) -> Tuple[str, bool]:
    if WIN:
        code, _ = _cmd(["netsh", "wlan", "delete", "profile", f"name={ssid}"])
    else:
        code, _ = _admin(["nmcli", "connection", "delete", "id", ssid])
    scan()
    return (f"Forgot {ssid}", True) if code == 0 else ("Could not forget it", False)


# --- clock ----------------------------------------------------------------------------------------
TIME_URL = "https://api.autodarts.com/"


def internet_time() -> Optional[float]:
    """The time from a web server's Date header (1 s exact), corrected for half the round trip."""
    import email.utils  # loaded here, not at start: slow to load on the Pi
    import urllib.error
    import urllib.request
    t0 = time.time()
    req = urllib.request.Request(TIME_URL, method="HEAD", headers={"User-Agent": "AutodartsScoreboard"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            date = r.headers.get("Date")
    except urllib.error.HTTPError as e:
        date = e.headers.get("Date")
    except OSError:
        return None
    t1 = time.time()
    if not date:
        return None
    return email.utils.parsedate_to_datetime(date).timestamp() + 0.5 + (t1 - t0) / 2


def check_clock() -> Tuple[str, bool]:
    ref = internet_time()
    status.changed(clock_offset=None if ref is None else time.time() - ref)
    return ("", True) if ref is not None else ("No internet to check the time", False)


def sync_time() -> Tuple[str, bool]:
    if WIN:
        code, out = _cmd(["w32tm", "/resync", "/force"], 30)
        if code != 0 and ("access" in out.lower() or "zugriff" in out.lower()):
            check_clock()
            return "Needs administrator rights on this PC", False
    else:
        code = 1
        for args in (["chronyc", "-a", "makestep"], ["systemctl", "restart", "systemd-timesyncd"]):
            code, _ = _admin(args, 30)
            if code == 0:
                time.sleep(3)  # give the time service a moment
                break
        ref = internet_time()
        if ref is not None and abs(time.time() - ref) > 2:
            # no time service did it: set the clock from the internet time directly
            code, _ = _admin(["date", "-u", "-s", "@" + str(int(round(ref)))])
    check_clock()
    off = status.clock_offset
    if off is not None and abs(off) <= 2:
        return "Time is correct", True
    return ("Could not set the time", False) if code != 0 else ("Time synced", True)


# --- board software updates (the updater runs as root in its own services; this only starts them) -----
UPDATE_STATE = "/var/lib/autodarts-btt/update.json"
_update = {"mtime": None, "data": {}}


def update_state() -> dict:
    """What the updater last wrote: current/latest version, available, phase, progress, message ..."""
    try:
        mtime = os.stat(UPDATE_STATE).st_mtime
    except OSError:
        return {}
    if mtime != _update["mtime"]:
        try:
            with open(UPDATE_STATE, encoding="utf-8") as f:
                data = json.load(f)
            _update.update(mtime=mtime, data=data if isinstance(data, dict) else {})
        except (OSError, ValueError):
            pass  # being written right now: keep the last one
    return _update["data"]


def start_update(what: str) -> Tuple[str, bool]:
    """what: "check" (is a newer version out?) or "install". Returns at once; the state file follows."""
    if WIN or what not in ("check", "install"):
        return "Only on the Pi", False
    code, out = _cmd(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", f"autodarts-btt-{what}.service"])
    return ("", True) if code == 0 else ("Could not start the updater: " + out.strip()[-120:], False)
