"""
Board settings for the BTT Pi Autodarts board - http://autodarts.local/settings

Everything someone without a screen or a terminal needs now and then: Autodarts updates (automatic or
by hand, stable or beta, a chosen version, a fresh install), the LED lighting, the clock, system updates,
saved Wi-Fi networks, SSH, logs, restart and shut down.

Long tasks run one at a time in the background and the page shows their output live. Used by portal.py,
which runs as root; Autodarts itself belongs to a normal user and is handled as that user.
"""
import glob
import json
import os
import pwd
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

INSTALLER = "https://autodarts.sh"        # the official Autodarts installer
TAILSCALE_INSTALLER = "https://tailscale.com/install.sh"  # the official Tailscale installer
RELEASES = "https://releases.autodarts.com/headless/downloads/downloads.{track}.json"  # every release
PLATFORM = {"aarch64": "linux-arm64", "x86_64": "linux-amd64", "armv7l": "linux-armv7"}.get(os.uname().machine, "linux-arm64")
HERE = os.path.dirname(os.path.abspath(__file__))
# Autodarts' automatic-update files: next to this file (installed by wifi-portal/install.sh), or beside
# this folder (board software release: /opt/autodarts-btt/current/auto-update)
UPDATER_DIR = next((d for d in (os.path.join(HERE, "auto-update"), os.path.join(os.path.dirname(HERE), "auto-update"))
                    if os.path.isdir(d)), os.path.join(HERE, "auto-update"))
BOARD_SW = "/opt/autodarts-btt/current"                  # the board software in use (scoreboard, this page, ...)
BOARD_SW_STATE = "/var/lib/autodarts-btt/update.json"   # written by its updater
SETUP_CONNECTION = "autodarts-setup"     # our own setup Wi-Fi, never listed as a saved network
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
VERSION = re.compile(r"^v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?)$")
TIMEZONE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+){0,2}$")


def run(cmd, timeout=30, input=None):
    """Run a command, return (exit code, output)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input, errors="replace")
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def board_user():
    """The account that runs Autodarts (Autodarts in its home), else the first normal user."""
    for p in glob.glob("/home/*/.local/share/autodarts/autodarts") + glob.glob("/home/*/.config/systemd/user/autodarts.service"):
        try:
            return pwd.getpwuid(os.stat(p).st_uid)
        except KeyError:
            pass
    users = sorted((u for u in pwd.getpwall() if 1000 <= u.pw_uid < 60000 and u.pw_dir.startswith("/home/")),
                   key=lambda u: u.pw_uid)
    return users[0] if users else None


def as_user(u, *cmd):
    """A command line that runs as the Autodarts user, with its own systemd (systemctl --user) reachable."""
    return ["runuser", "-u", u.pw_name, "--", "env", f"HOME={u.pw_dir}", f"USER={u.pw_name}", f"LOGNAME={u.pw_name}",
            f"XDG_RUNTIME_DIR=/run/user/{u.pw_uid}", f"PATH={u.pw_dir}/.local/bin:/usr/local/bin:/usr/bin:/bin",
            "NO_COLOR=1", *cmd]


def user_unit(u, verb, unit):
    return run(as_user(u, "systemctl", "--user", verb, "-q", unit), timeout=40)[0] == 0


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


class Job:
    """One long task at a time (updates, installs, sign-ins), with its output kept for the page."""

    def __init__(self):
        self.lock = threading.Lock()
        self.name, self.lines, self.running, self.ok, self.started = "", [], False, None, 0.0

    def start(self, name, steps, after=None) -> bool:
        with self.lock:
            if self.running:
                return False
            self.name, self.lines, self.running, self.ok, self.started = name, [], True, None, time.time()
        threading.Thread(target=self._run, args=(steps, after), daemon=True).start()
        return True

    def add(self, line):
        self.lines.append(line)
        del self.lines[:-600]

    def _run(self, steps, after):
        ok = True
        env = dict(os.environ, DEBIAN_FRONTEND="noninteractive", NO_COLOR="1", TERM="dumb")
        try:
            for label, cmd in steps:
                if label:
                    self.add(f"› {label}")
                if callable(cmd):  # a Python step: gets the job's "add a line" and says whether it worked
                    try:
                        rc = 0 if cmd(self.add) else 1
                    except Exception as e:  # noqa: BLE001 - shown on the page instead
                        self.add(f"Error: {e}"); rc = 1
                    if rc != 0:
                        ok = False
                        break
                    continue
                try:
                    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         text=True, errors="replace", bufsize=1, env=env)
                    for line in p.stdout:
                        line = ANSI.sub("", line.rstrip("\n")).split("\r")[-1].rstrip()
                        if line:
                            self.add(line)
                    rc = p.wait()
                except OSError as e:
                    self.add(str(e)); rc = 1
                if rc != 0:
                    self.add(f"That did not work (code {rc}).")
                    ok = False
                    break
            if ok and after:
                after(self)
        finally:
            self.add("Finished." if ok else "Stopped.")
            self.ok, self.running = ok, False

    def view(self):
        return {"name": self.name, "running": self.running, "ok": self.ok, "lines": self.lines[-400:]} if self.name else None


# --------------------------------------------------------------------------------------------------- cameras
# Which resolution works is not always what a camera promises: on the BTT Pi, one camera of a set of three
# identical ones delivered no picture at all at 1280x720 and 1280x960, but ran fine at every other size.
# So the board tries the sizes all cameras offer and keeps the first one where every camera really streams.
AD_API = "http://127.0.0.1:3180"
CAM_STATE = "/var/lib/autodarts-wifi-portal/cameras.json"   # the cameras last checked, and the result
PREFERRED = [(1280, 720), (1920, 1080)]                     # Autodarts' own default first, then Full HD


def ad_api(method, path, body=None, timeout=15):
    """The board's Autodarts API. Returns (status, JSON or None); status 0 = not reachable."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(AD_API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode(errors="replace")
            return r.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except (OSError, ValueError):
        return 0, None


def camera_info():
    """The selected cameras, their frame rates, the size in use and the sizes all of them offer (best first)."""
    st, cfg = ad_api("GET", "/api/config")
    st2, devs = ad_api("GET", "/api/devices")
    if st != 200 or st2 != 200 or not isinstance(cfg, dict) or not isinstance(devs, list):
        return None
    cam = cfg.get("cam") or {}
    ids, fps = cam.get("cams") or [], cam.get("fps") or 30
    chosen = [d for d in devs if d.get("id") in ids]
    common = None
    for d in chosen:
        modes = {(r["width"], r["height"]) for f in d.get("formats", []) if f.get("name") == "MJPG"
                 for r in f.get("resolutions", []) if max(r.get("framerates") or [0]) >= fps and r.get("width", 0) >= 640}
        common = modes if common is None else common & modes
    order = sorted(common or [], key=lambda m: (PREFERRED.index(m) if m in PREFERRED else len(PREFERRED),
                                               abs(m[0] * m[1] - 1280 * 720)))
    _, stats = ad_api("GET", "/api/cams/stats")
    return {"ids": ids, "fps": fps, "names": [d.get("card", "Camera") for d in chosen],
            "live": (stats or {}).get("fps") or [], "size": (cam.get("width"), cam.get("height")),
            "modes": order}


def read_cam_state() -> dict:
    try:
        return json.loads(read(CAM_STATE, "{}"))
    except ValueError:
        return {}


def find_camera_size(say) -> bool:
    """Try the sizes all cameras offer and keep the first one where every camera streams steadily."""
    info = camera_info()
    if info is None:
        say("Autodarts is not answering yet – try again in a minute.")
        return False
    if not info["ids"]:
        say("No cameras are selected in Autodarts. Plug them in and wait a moment.")
        return False
    n, target = len(info["ids"]), info["fps"]
    say(f"{n} camera{'s' if n != 1 else ''} found. Sizes all of them offer: "
        + ", ".join(f"{w}×{h}" for w, h in info["modes"]))
    before = info["size"]
    for w, h in info["modes"][:7]:
        say(f"Trying {w}×{h} …")
        ad_api("PATCH", "/api/config", {"cam": {"width": w, "height": h}})
        ad_api("PUT", "/api/start")          # wakes detection from standby, so the cameras really stream
        time.sleep(10)
        samples = []
        for _ in range(3):
            _, st = ad_api("GET", "/api/cams/stats")
            samples.append(list((st or {}).get("fps") or []))
            time.sleep(2)
        worst = [min(x) for x in zip(*samples)] if samples and all(len(x) == n for x in samples) else []
        good = len(worst) == n and min(worst) >= target * 0.6
        say("   " + ", ".join(f"camera {i + 1}: {f} fps" for i, f in enumerate(worst)) + ("   → works" if good else "   → not stable"))
        if good:
            os.makedirs(os.path.dirname(CAM_STATE), exist_ok=True)
            with open(CAM_STATE, "w") as f:
                json.dump({"ids": info["ids"], "size": [w, h], "ok": True, "at": time.time()}, f)
            say(f"Using {w}×{h}. All cameras show a picture.")
            return True
    if before[0]:
        ad_api("PATCH", "/api/config", {"cam": {"width": before[0], "height": before[1]}})
    os.makedirs(os.path.dirname(CAM_STATE), exist_ok=True)
    with open(CAM_STATE, "w") as f:
        json.dump({"ids": info["ids"], "ok": False, "at": time.time()}, f)
    say("No size worked for every camera. Check the cables, or plug the cameras into other USB ports.")
    return False


# ------------------------------------------------------------------------------------------- LED sign-in
LED_BOARD = re.compile(r"^\s*(\d+)\. .*\[([^\[\]]+)\]$")   # login.py's list:  "  2. Name  [board ID]"
LED_ASKS = b"Which one is this board?"


def own_board_id(u) -> str:
    """The Autodarts ID of this very board ("" before it is on an account)."""
    _, system = ad_api("GET", "/api/system")
    system = system if isinstance(system, dict) else {}
    bid = ((system.get("config") or {}).get("auth") or {}).get("boardId")
    if not bid:  # Autodarts is not running: its settings file knows it too
        m = re.search(r"^\s*board_id\s*=\s*['\"]([^'\"]+)", read(f"{u.pw_dir}/.config/autodarts/config.toml"), re.M)
        bid = m.group(1) if m else ""
    return str(bid)


def link_leds(cmd, board_id, say) -> bool:
    """Run AutoGlow's login.py. On an account with several boards it asks in the terminal which one this is.
    Nobody can type there from the page, but the board knows its own ID, so the answer is given here."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    number, rest, unknown = "", b"", False
    while True:
        chunk = os.read(p.stdout.fileno(), 4096)
        *lines, rest = (rest + chunk).split(b"\n")
        if not chunk and rest:
            lines, rest = [rest], b""
        for raw in lines:
            line = ANSI.sub("", raw.decode(errors="replace")).rstrip()
            m = LED_BOARD.match(line)
            if m and board_id and m.group(2) == board_id:
                number = m.group(1)
            if line and not unknown:
                say(line)
        if not chunk:
            break
        if LED_ASKS in rest:  # the question has no line end: it waits for the answer
            rest = b""
            if number:
                p.stdin.write(number.encode() + b"\n")
                p.stdin.close()
            else:
                unknown = True  # no answer: login.py stops without saving, its error text helps nobody
                p.stdin.close()
    rc = p.wait()
    if unknown:
        say("This board is not one of the boards on that Autodarts account. Sign in with the account this board belongs to."
            if board_id else "This board is not on an Autodarts account yet. Open http://autodarts.local and set it up first, "
            "then link the LED lighting again.")
    elif rc != 0:
        say(f"That did not work (code {rc}).")
    return rc == 0 and not unknown


class Maintenance:
    def __init__(self, change_wifi):
        self.change_wifi = change_wifi   # asks the Wi-Fi helper to open the setup Wi-Fi
        self.job = Job()
        self.available = {}              # {"stable": [newest first], "beta": [...], "checked": time}
        self._fetching = False
        self._state, self._state_at = None, 0.0
        self.lock = threading.Lock()

    def camera_watch(self) -> None:
        """Runs in the background: when the set of cameras is new or changed (a fresh board, a swapped
        camera), find a size that works for all of them - nobody has to do anything."""
        while True:
            time.sleep(30)
            try:
                info = camera_info()
                if not info or not info["ids"] or self.job.running:
                    continue
                if sorted(info["ids"]) != sorted(read_cam_state().get("ids") or []):
                    log_line = "New or changed cameras – finding settings that work for all of them"
                    print(time.strftime("%H:%M:%S"), log_line, flush=True)
                    self.job.start("Checking the cameras", [(log_line, find_camera_size)])
            except Exception as e:  # noqa: BLE001 - never stop watching
                print(time.strftime("%H:%M:%S"), f"camera check: {e}", flush=True)

    # ------------------------------------------------------------------------------------ state
    def state(self) -> dict:
        with self.lock:
            if self._state and time.monotonic() - self._state_at < 2:
                out = dict(self._state)
            else:
                out = self._collect()
                self._state, self._state_at = out, time.monotonic()
        self.load_releases()
        out["job"] = self.job.view()
        out["now"] = time.time()
        if out["autodarts"].get("installed"):
            out["autodarts"] = dict(out["autodarts"], available=self.available)
        return out

    def load_releases(self, force=False) -> None:
        """Every Autodarts release for this board, from the official release index (refreshed hourly)."""
        if self._fetching or (not force and time.time() - self.available.get("checked", 0) < 3600):
            return
        self._fetching = True

        def fetch():
            found = {}
            try:
                for track in ("stable", "beta"):
                    try:
                        # the release server turns away Python's default user agent
                        req = urllib.request.Request(RELEASES.format(track=track), headers={"User-Agent": "autodarts-board-settings"})
                        with urllib.request.urlopen(req, timeout=15) as r:
                            data = json.loads(r.read().decode())
                        found[track] = [v["version"] for v in data.get("platforms", {}).get(PLATFORM, []) if v.get("version")]
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
                if found:
                    self.available = dict(found, checked=time.time())
            finally:
                self._fetching = False
        threading.Thread(target=fetch, daemon=True).start()

    def _collect(self) -> dict:
        u = board_user()
        out = {"user": u.pw_name if u else "", "autodarts": {"installed": False}, "leds": None}
        if u:
            binary = f"{u.pw_dir}/.local/share/autodarts/autodarts"
            if os.path.exists(binary):
                rc, ver = run([binary, "--version"], timeout=10)
                ver = ver.splitlines()[-1].strip() if rc == 0 and ver else "?"
                out["autodarts"] = {
                    "installed": True, "version": ver, "track": "beta" if "-" in ver else "stable",
                    "running": user_unit(u, "is-active", "autodarts.service"),
                    "autoUpdate": user_unit(u, "is-enabled", "autodarts-update.timer"),
                }
                info = camera_info()
                if info:
                    out["autodarts"]["cams"] = {
                        "names": info["names"], "live": info["live"], "target": info["fps"],
                        "size": f"{info['size'][0]}x{info['size'][1]}" if info["size"][0] else "",
                        "modes": [f"{w}x{h}" for w, h in info["modes"]]}
            if os.path.exists(f"{u.pw_dir}/.config/systemd/user/autoglow2.service"):
                try:
                    signed = bool(json.loads(read(f"{u.pw_dir}/autoglow2/secrets.json", "{}")))
                except ValueError:
                    signed = False
                out["leds"] = {"on": user_unit(u, "is-active", "autoglow2.service"), "signedIn": signed}

        tz = dict(line.split("=", 1) for line in run(["timedatectl", "show", "-p", "Timezone", "-p", "NTPSynchronized"])[1].splitlines()
                  if "=" in line)
        mem = {k: int(v.split()[0]) for k, v in (l.split(":", 1) for l in read("/proc/meminfo").splitlines() if ":" in l)}
        disk = shutil.disk_usage("/")
        wifi, cable = "", False
        for line in run(["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device"])[1].splitlines():
            typ, state, con = (line.split(":", 2) + ["", ""])[:3]
            if state == "connected" and typ == "wifi":
                wifi = SETUP_CONNECTION if con == SETUP_CONNECTION else con
            if state == "connected" and typ == "ethernet":
                cable = True
        saved = []
        for line in run(["nmcli", "-t", "-f", "NAME,TYPE,ACTIVE", "connection", "show"])[1].splitlines():
            parts = line.replace(r"\:", "\0").split(":")
            if len(parts) == 3 and parts[1] == "802-11-wireless" and parts[0] != SETUP_CONNECTION:
                saved.append({"name": parts[0].replace("\0", ":"), "active": parts[2] == "yes"})
        out["tailscale"] = self._tailscale()
        out["boardsw"] = self._board_software()
        osname = next((l.split("=", 1)[1].strip('"') for l in read("/etc/os-release").splitlines() if l.startswith("PRETTY_NAME=")), "")
        out["system"] = {
            "os": osname,
            "temp": round(int(read("/sys/class/thermal/thermal_zone0/temp", "0") or 0) / 1000, 1),
            "uptime": float(read("/proc/uptime", "0").split()[0]),
            "memUsed": round((mem.get("MemTotal", 0) - mem.get("MemAvailable", 0)) / 1024),
            "memTotal": round(mem.get("MemTotal", 0) / 1024),
            "diskFree": round(disk.free / 1e9, 1), "diskTotal": round(disk.total / 1e9, 1),
            "ips": [ip for ip in run(["hostname", "-I"])[1].split() if "." in ip],
            "wifi": wifi, "cable": cable, "saved": saved,
            "tz": tz.get("Timezone", ""), "ntp": tz.get("NTPSynchronized") == "yes",
            "ssh": run(["systemctl", "is-active", "-q", "ssh.service"])[0] == 0,
            "rebootNeeded": os.path.exists("/run/reboot-required"),
        }
        return out

    @staticmethod
    def _board_software():
        """The board software's version and what its updater last found (None without the updater)."""
        if not os.path.isdir(BOARD_SW):
            return None
        try:
            st = json.loads(read(BOARD_SW_STATE, "{}"))
        except ValueError:
            st = {}
        keep = ("latest", "available", "needs_image", "notes", "error", "note", "checked", "phase", "progress",
                "target", "message", "detail", "started", "finished")
        out = {k: st.get(k) for k in keep if k in st}
        image = read("/etc/autodarts-btt/image").strip()
        if not image and read("/etc/autodarts-btt/setup").startswith("script"):
            image = "none (set up with setup-autodarts.sh)"
        out.update(current=read(BOARD_SW + "/VERSION").strip(), image=image)
        return out

    @staticmethod
    def _tailscale():
        """None when Tailscale is not installed, else its state, address and name."""
        if not shutil.which("tailscale"):
            return None
        try:
            p = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=10)
            st = json.loads(p.stdout or "{}")
        except (OSError, subprocess.TimeoutExpired, ValueError):
            st = {}
        me = st.get("Self") or {}
        return {"state": st.get("BackendState", "") or "Stopped",
                "ips": [ip for ip in (me.get("TailscaleIPs") or []) if "." in ip],
                "name": (me.get("DNSName") or "").rstrip("."),
                "tailnet": (st.get("CurrentTailnet") or {}).get("Name", "")}

    def log(self, what: str) -> str:
        u = board_user()
        uid = str(u.pw_uid) if u else "1000"
        cmds = {
            "autodarts": ["journalctl", f"_UID={uid}", "_SYSTEMD_USER_UNIT=autodarts.service", "-n", "300"],
            "leds": ["journalctl", f"_UID={uid}", "_SYSTEMD_USER_UNIT=autoglow2.service", "-n", "300"],
            "updates": ["journalctl", f"_UID={uid}", "_SYSTEMD_USER_UNIT=autodarts-update.service", "-n", "200"],
            "setup": ["journalctl", "-u", "autodarts-wifi-portal.service", "-n", "300"],
            "tailscale": ["journalctl", "-u", "tailscaled.service", "-n", "200"],
            "system": ["journalctl", "-b", "-p", "warning", "-n", "300"],
        }
        cmd = cmds.get(what)
        if not cmd:
            return ""
        return run(cmd + ["--no-pager", "-o", "short"], timeout=30)[1] or "(nothing logged yet)"

    # ------------------------------------------------------------------------------------ actions
    def act(self, a: str, b: dict) -> dict:
        """One button on the page. Returns {ok, msg}; long tasks start a job the page then shows."""
        self._state_at = 0  # show the result on the next refresh
        u = board_user()
        need_user = {"ad-update", "ad-check", "ad-install", "ad-restart", "autoupdate", "leds", "leds-login", "ssh"}
        if a in need_user and not u:
            return {"ok": False, "msg": "No user account found on the board."}
        jobs = {"ad-update", "ad-install", "leds-login", "sys-update", "ts-install", "ts-up", "ts-remove"}
        if a in jobs and self.job.running:
            return {"ok": False, "msg": f"Please wait: “{self.job.name}” is still running."}

        if a == "ad-update":
            updater = f"{u.pw_dir}/.local/bin/autodarts-auto-update"
            cmd = as_user(u, updater) if os.path.exists(updater) else \
                as_user(u, "sh", "-c", "autodarts update && systemctl --user restart autodarts.service")
            self.job.start("Updating Autodarts", [("Looking for a newer Autodarts", cmd)])
            return {"ok": True, "msg": "Looking for updates…"}

        if a == "ad-check":
            self.load_releases(force=True)
            return {"ok": True, "msg": "Looking for new versions…"}

        if a == "ad-install":
            version = str(b.get("version") or "").strip()
            if version:
                m = VERSION.match(version)
                if not m:
                    return {"ok": False, "msg": "That does not look like a version number (example: 3.0.0-beta.2)."}
                flags, title = f"-V {m.group(1)}", f"Installing Autodarts {m.group(1)}"
            else:
                beta = b.get("track") == "beta"
                flags, title = ("-b" if beta else "-s"), f"Installing the newest Autodarts {'beta' if beta else 'stable'}"
            uid = u.pw_uid
            steps = [
                ("Letting Autodarts start with the board", ["sh", "-c", f"loginctl enable-linger {u.pw_name} && "
                 f"for i in $(seq 30); do [ -S /run/user/{uid}/bus ] && exit 0; sleep 1; done; exit 1"]),
                ("Downloading and installing Autodarts (sign-in, board and calibration are kept)",
                 as_user(u, "bash", "-c", f"set -o pipefail; cd ~ && curl -fsSL {INSTALLER} | bash -s -- --headless {flags} --no-color")),
                ("Starting Autodarts", as_user(u, "sh", "-c", "systemctl --user is-enabled -q autodarts.service "
                 "|| ~/.local/bin/autodarts service install </dev/null; systemctl --user restart autodarts.service")),
            ]
            self.job.start(title, steps)
            return {"ok": True, "msg": title + "…"}

        if a == "cam-auto":
            if self.job.running:
                return {"ok": False, "msg": f"Please wait: “{self.job.name}” is still running."}
            self.job.start("Checking the cameras", [("Finding settings that work for all cameras", find_camera_size)])
            return {"ok": True, "msg": "Testing the cameras – about a minute."}

        if a == "cam-size":
            info = camera_info()
            size = str(b.get("size") or "")
            if not info or size not in [f"{w}x{h}" for w, h in info["modes"]]:
                return {"ok": False, "msg": "That size is not offered by all cameras."}
            w, h = (int(x) for x in size.split("x"))
            st, _ = ad_api("PATCH", "/api/config", {"cam": {"width": w, "height": h}})
            ad_api("PUT", "/api/start")
            return {"ok": st == 200, "msg": f"Cameras now use {w}×{h}." if st == 200 else "That did not work."}

        if a == "ad-restart":
            ok = run(as_user(u, "systemctl", "--user", "restart", "autodarts.service"), timeout=60)[0] == 0
            return {"ok": ok, "msg": "Autodarts is restarting – about 20 seconds." if ok else "Could not restart Autodarts."}

        if a == "autoupdate":
            if b.get("on"):
                if not os.path.exists(os.path.join(UPDATER_DIR, "install.sh")):
                    return {"ok": False, "msg": "The updater files are missing on the board."}
                rc, out = run(as_user(u, "bash", os.path.join(UPDATER_DIR, "install.sh")), timeout=60)
                return {"ok": rc == 0, "msg": "Automatic updates are on." if rc == 0 else out[-300:]}
            ok = run(as_user(u, "systemctl", "--user", "disable", "--now", "autodarts-update.timer"))[0] == 0
            return {"ok": ok, "msg": "Automatic updates are off." if ok else "Could not switch them off."}

        if a == "leds":
            on = bool(b.get("on"))
            ok = run(as_user(u, "systemctl", "--user", "enable" if on else "disable", "--now", "autoglow2.service"), timeout=60)[0] == 0
            return {"ok": ok, "msg": ("LED lighting is on." if on else "LED lighting is off.") if ok else "That did not work."}

        if a == "leds-login":
            login = f"{u.pw_dir}/autoglow2/login.py"
            if not os.path.exists(login):
                return {"ok": False, "msg": "LED lighting is not installed."}
            self.job.start("Linking the LED lighting to Autodarts", [
                ("Open the link below, sign in and confirm. This page continues by itself.",
                 lambda say: link_leds(as_user(u, "python3", "-u", login), own_board_id(u), say)),
                ("Restarting the LED lighting", as_user(u, "systemctl", "--user", "try-restart", "autoglow2.service")),
            ])
            return {"ok": True, "msg": "Getting the sign-in link…"}

        if a == "time":
            return self.sync_time(b)

        if a == "sys-update":
            apt = ["apt-get", "-y", "-q", "-o", "DPkg::Lock::Timeout=300", "-o", "Dpkg::Options::=--force-confdef",
                   "-o", "Dpkg::Options::=--force-confold"]

            def done(job):
                if os.path.exists("/run/reboot-required"):
                    job.add("Restart the board to finish this update.")
            self.job.start("Updating the system", [
                ("Getting the list of updates", apt + ["update"]),
                ("Installing updates (do not switch the board off)", apt + ["upgrade"]),
                ("Cleaning up", apt + ["autoremove"]),
                ("", ["apt-get", "clean"]),
            ], after=done)
            return {"ok": True, "msg": "System update started…"}

        if a == "ssh":
            if b.get("on"):
                pw = str(b.get("password") or "")
                if not 8 <= len(pw) <= 64 or "\n" in pw:
                    return {"ok": False, "msg": "Please choose a password with 8 to 64 characters."}
                rc, out = run(["chpasswd"], input=f"{u.pw_name}:{pw}\n")
                if rc != 0:
                    return {"ok": False, "msg": "Could not set the password: " + out[-200:]}
                ok = run(["systemctl", "enable", "--now", "ssh.service"], timeout=60)[0] == 0
                return {"ok": ok, "msg": f"SSH is on. Log in as “{u.pw_name}” with your new password." if ok else "Could not start SSH."}
            ok = run(["systemctl", "disable", "--now", "ssh.service", "ssh.socket"], timeout=60)[0] == 0
            return {"ok": ok, "msg": "SSH is off." if ok else "Could not switch SSH off."}

        if a == "ts-install":
            self.job.start("Installing Tailscale", [
                ("Downloading and installing Tailscale", ["sh", "-c", f"set -e; curl -fsSL {TAILSCALE_INSTALLER} | sh"]),
                ("Starting Tailscale", ["systemctl", "enable", "--now", "tailscaled.service"]),
            ])
            return {"ok": True, "msg": "Installing Tailscale…"}

        if a == "ts-up":
            if not shutil.which("tailscale"):
                return {"ok": False, "msg": "Tailscale is not installed."}
            # The board keeps its own DNS (Tailscale's would change how it finds Autodarts)
            self.job.start("Connecting Tailscale", [
                ("If a link appears below: open it and sign in to Tailscale. This page continues by itself.",
                 ["tailscale", "up", "--accept-dns=false", "--timeout=600s"]),
                ("", ["tailscale", "ip", "-4"]),
            ])
            return {"ok": True, "msg": "Connecting…"}

        if a == "ts-down":
            ok = run(["tailscale", "down"], timeout=30)[0] == 0
            return {"ok": ok, "msg": "Tailscale is off. Turn it on again any time." if ok else "That did not work."}

        if a == "ts-logout":
            ok = run(["tailscale", "logout"], timeout=30)[0] == 0
            return {"ok": ok, "msg": "Signed out of Tailscale." if ok else "That did not work."}

        if a == "ts-remove":
            self.job.start("Removing Tailscale", [
                ("Signing out", ["sh", "-c", "tailscale logout || true"]),
                ("Removing Tailscale", ["apt-get", "-y", "-q", "-o", "DPkg::Lock::Timeout=300", "purge", "tailscale"]),
            ])
            return {"ok": True, "msg": "Removing Tailscale…"}

        if a == "wifi-forget":
            name = str(b.get("name") or "")
            saved = [s["name"] for s in (self._collect()["system"]["saved"])]
            if name not in saved:
                return {"ok": False, "msg": "That Wi-Fi is not saved."}
            ok = run(["nmcli", "connection", "delete", name])[0] == 0
            return {"ok": ok, "msg": f"“{name}” forgotten." if ok else "Could not forget it."}

        if a == "wifi-new":
            self.change_wifi()
            return {"ok": True, "msg": "In about 10 seconds the board opens the Wi-Fi “Autodarts-Setup”. Join it with your phone."}

        if a in ("reboot", "shutdown"):
            threading.Timer(2, run, [["systemctl", "reboot" if a == "reboot" else "poweroff"]]).start()
            return {"ok": True, "msg": "Restarting – back in about a minute." if a == "reboot" else
                    "Shutting down. Wait 20 seconds before unplugging."}

        if a == "sw-check":   # quick: wait for the answer, so the page shows it right away
            run(["systemctl", "start", "autodarts-btt-check.service"], timeout=90)
            sw = self._board_software() or {}
            return {"ok": not sw.get("error"), "msg": sw.get("error") or (
                f"Version {sw.get('latest')} is ready." if sw.get("available") else
                f"Version {sw.get('latest')} needs a newer SD card image." if sw.get("needs_image") else
                sw.get("note") or "The board software is up to date.")}

        if a == "sw-install":
            ok = run(["systemctl", "start", "--no-block", "autodarts-btt-install.service"])[0] == 0
            return {"ok": ok, "msg": "Updating – the page and the scoreboard restart once (about 20 seconds)." if ok
                    else "Could not start the update."}

        if a == "job-clear":
            if not self.job.running:
                self.job.name = ""
            return {"ok": True, "msg": ""}

        return {"ok": False, "msg": "Unknown action."}

    def sync_time(self, b: dict) -> dict:
        """Internet time if there is any; otherwise the phone's clock. Also takes over the phone's time zone."""
        msgs = []
        tz = str(b.get("tz") or "")
        current = run(["timedatectl", "show", "-p", "Timezone", "--value"])[1]
        if tz and tz != current and TIMEZONE.match(tz) and os.path.exists(f"/usr/share/zoneinfo/{tz}"):
            if run(["timedatectl", "set-timezone", tz])[0] == 0:
                msgs.append(f"Time zone set to {tz}.")
        chrony = bool(shutil.which("chronyc"))

        def synced() -> bool:
            if chrony:  # chrony's own answer; timedatectl's flag drops for a moment after a forced step
                return bool(re.search(r"Leap status\s*:\s*Normal", run(["chronyc", "tracking"])[1]))
            return run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])[1] == "yes"

        ok = synced()
        if not ok:  # ask the time servers right now instead of waiting for the next regular check
            if chrony:
                run(["chronyc", "-a", "burst", "4/4"])
            else:
                run(["systemctl", "restart", "systemd-timesyncd"])
            for _ in range(8):
                time.sleep(1)
                if synced():
                    ok = True
                    break
        if ok:
            if chrony:
                run(["chronyc", "-a", "makestep"])
            msgs.append("Clock is synced with internet time.")
        else:
            try:
                phone = float(b.get("epoch") or 0) / 1000
            except (TypeError, ValueError):
                phone = 0
            if phone > 1.7e9 and abs(phone - time.time()) > 2:
                run(["date", "-s", f"@{phone:.0f}"])
                run(["hwclock", "-w"])
                msgs.append("No internet time – clock set from your phone.")
            else:
                msgs.append("Clock is correct (no internet time right now).")
        return {"ok": True, "msg": " ".join(msgs)}


# ---------------------------------------------------------------------------------------------- page
# Line icons (24x24, drawn with the text colour). No emoji: they look different on every phone.
ICONS = {
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    "bulb": '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "wifi": '<path d="M2 8.8a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.5" r=".8"/>',
    "chip": '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
    "terminal": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M12 15h5"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
    "restart": '<path d="M4 13a8 8 0 1 0 2.3-5.7L4 9.5"/><path d="M4 4v5.5h5.5"/>',
    "power": '<path d="M12 3v9"/><path d="M6.3 7a8 8 0 1 0 11.4 0"/>',
    "download": '<path d="M12 4v11m-5-5 5 5 5-5M5 20h14"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "camera": '<path d="M3 8a2 2 0 0 1 2-2h2.5L9 4h6l1.5 2H19a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><circle cx="12" cy="13" r="3.5"/>',
    "link": '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
    "back": '<path d="m15 18-6-6 6-6"/>',
    "settings": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M16 7l3 3M18 5l2 2"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.8 2.8L16 10"/>',
    "box": '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="m3 8 9 5 9-5M12 13v8"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
}


def svg(name: str) -> str:
    return ('<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + ICONS.get(name, "") + "</svg>")


def icons(page: str) -> str:
    """Put the icons into a page: __I_name__ becomes the SVG."""
    return re.sub(r"__I_([a-z]+)__", lambda m: svg(m.group(1)), page)


EXTRA_STYLE = """
[hidden]{display:none!important}
.back{display:inline-flex;align-items:center;gap:2px;color:var(--mut);text-decoration:none;font-size:15px;margin-left:-6px}
.back .i{width:20px;height:20px}
.head{display:flex;align-items:center;gap:8px;margin:30px 0 8px 4px;color:var(--mut);font-size:13px;font-weight:600;letter-spacing:.06em;text-transform:uppercase}
.head .i{width:16px;height:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.row{display:flex;justify-content:space-between;align-items:center;gap:14px;min-height:50px;padding:10px 16px;border-top:1px solid var(--line)}
.card>.row:first-child,.card>div:first-child>.row:first-child{border-top:0}
.row>span{color:var(--mut)}.row>b{font-weight:500;text-align:right;word-break:break-word}
.act{display:flex;align-items:center;gap:12px;width:100%;min-height:50px;padding:10px 16px;border:0;border-top:1px solid var(--line);
background:none;color:var(--acc);font:inherit;font-weight:500;text-align:left;text-decoration:none;cursor:pointer}
.act:hover{background:#ffffff08}.act:disabled{opacity:.35;cursor:default}.act .i{width:19px;height:19px;flex:none}
.act.red{color:var(--red)}.act .end{margin-left:auto;color:var(--mut);width:16px;height:16px}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:7px;background:var(--mut);vertical-align:1px}
.dot.on{background:var(--acc)}.dot.off{background:var(--red)}
.sw{position:relative;width:46px;height:28px;flex:none;margin:0}.sw input{opacity:0;width:0;height:0;position:absolute}
.sw i{position:absolute;inset:0;background:#3f3f46;border-radius:28px;transition:.2s;cursor:pointer}
.sw i:before{content:"";position:absolute;width:22px;height:22px;left:3px;top:3px;background:#fff;border-radius:50%;transition:.2s}
.sw input:checked+i{background:var(--acc)}.sw input:checked+i:before{transform:translateX(18px)}
.field{padding:12px 16px;border-top:1px solid var(--line)}.card>.field:first-child{border-top:0}
.field select,.field input{width:100%;padding:11px 12px;font:inherit;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--txt);margin:0}
.field select:focus,.field input:focus{outline:none;border-color:var(--acc)}
.hint{color:var(--mut);font-size:14px;padding:8px 16px 0;margin:0}
.lbl{display:block;margin:0 0 8px;font-size:14px;font-weight:500;color:var(--mut)}
.note{background:#422006;color:#fde68a;font-size:15px;padding:10px 16px;border-top:1px solid var(--line)}
pre{background:#000;color:#d4d4d8;padding:12px 16px;margin:0;font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
white-space:pre-wrap;word-break:break-word;max-height:50vh;overflow:auto;border-top:1px solid var(--line)}pre a{color:var(--acc)}
.bar{height:2px;background:var(--line);overflow:hidden}.bar i{display:block;height:100%;width:35%;background:var(--acc);animation:b 1.2s ease-in-out infinite}
@keyframes b{from{transform:translateX(-100%)}to{transform:translateX(300%)}}
.toast{position:fixed;left:16px;right:16px;bottom:16px;max-width:520px;margin:0 auto;padding:13px 16px;border-radius:12px;
background:#27272a;color:var(--txt);border:1px solid #3f3f46;box-shadow:0 10px 40px #000a;font-size:15px;z-index:9}
.toast.bad{border-color:#7f1d1d;background:#2a1414;color:#fecaca}
.app{display:flex;min-height:100vh}
.side{width:248px;flex:none;position:sticky;top:0;height:100vh;display:flex;flex-direction:column;padding:22px 14px;
border-right:1px solid var(--line);background:var(--bg);overflow-y:auto}
.side .back{margin:0 6px}.brand{font-size:22px;font-weight:650;letter-spacing:-.02em;margin:16px 12px 14px}
.side nav a{display:flex;align-items:center;gap:12px;padding:10px 12px;margin-bottom:2px;border-radius:10px;color:var(--mut);
text-decoration:none;font-weight:500}.side nav a:hover{background:#ffffff08;color:var(--txt)}
.side nav a.on{background:var(--card);color:var(--txt)}.side nav a.on .i{color:var(--acc)}.side nav .i{width:19px;height:19px}
.foot2{margin:auto 12px 0;padding-top:16px;font-size:13px;color:var(--mut)}
main.set{flex:1;min-width:0;max-width:680px;margin:0 auto;padding:30px 28px 60px}
.topbar{display:flex;align-items:center;gap:8px;margin-bottom:18px}.topbar h1{margin:0;font-size:28px;letter-spacing:-.02em}
.menu{display:none;background:none;border:0;color:var(--txt);padding:6px;margin-left:-8px;cursor:pointer}.menu .i{width:24px;height:24px}
.pane{display:none}.pane.on{display:block}.pane>.head:first-child{margin-top:0}
.scrim{display:none}
@media (max-width:760px){
.side{position:fixed;left:0;top:0;bottom:0;z-index:20;width:272px;transform:translateX(-102%);transition:transform .22s ease}
.side.open{transform:none;box-shadow:0 0 60px #000}
.scrim.open{display:block;position:fixed;inset:0;background:#000a;z-index:19}
.menu{display:inline-flex}main.set{padding:14px 16px 60px}.topbar h1{font-size:24px}}
.ok{color:var(--acc)}.bad{color:var(--red)}.small{font-size:14px;color:var(--mut)}
.mini{background:none;border:0;color:var(--red);font:inherit;font-size:15px;cursor:pointer;padding:6px 0}"""

SETTINGS_PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Board settings</title><style>__STYLE__ __EXTRA__</style></head><body><div class="app">
<aside class="side" id="side">
  <a class="back" href="/">__I_back__Autodarts</a>
  <div class="brand">Settings</div>
  <nav>
    <a href="#autodarts">__I_target__Autodarts</a>
    <a href="#leds">__I_bulb__LED lighting</a>
    <a href="#time">__I_clock__Time</a>
    <a href="#network">__I_wifi__Network</a>
    <a href="#system">__I_chip__System</a>
    <a href="#software">__I_box__Board software</a>
    <a href="#remote">__I_globe__Remote access</a>
    <a href="#logs">__I_file__Logs</a>
  </nav>
  <p class="foot2" id="conn">&nbsp;</p>
</aside>
<div class="scrim" id="scrim" onclick="menu(false)"></div>
<main class="set">
<div class="topbar"><button class="menu" onclick="menu(true)" aria-label="Menu">__I_menu__</button><h1 id="title">Autodarts</h1></div>

<div id="jobBox" hidden>
  <div class="head">__I_box__<span id="jobName"></span></div>
  <div class="card"><div class="bar" id="jobBar"><i></i></div>
    <div class="row"><span id="jobState"></span><button class="mini" id="jobClose" style="color:var(--acc)" onclick="act('job-clear')">Close</button></div>
    <pre id="jobLog"></pre></div>
</div>

<section class="pane" id="p-autodarts">
<div class="card" id="adNone" hidden>
  <div class="row"><span>Autodarts is not installed</span></div>
  <button class="act job" onclick="act('ad-install',{track:'beta'},'Install Autodarts? This takes a few minutes.')">__I_download__Install Autodarts</button>
</div>
<div id="adYes">
  <div class="card">
    <div class="row"><span>Version</span><b id="adVer"></b></div>
    <div class="row"><span>Status</span><b id="adRun"></b></div>
    <div class="row"><span>Automatic updates</span><label class="sw"><input type="checkbox" id="adAuto" onchange="act('autoupdate',{on:this.checked})"><i></i></label></div>
    <button class="act job" onclick="act('ad-update')">__I_refresh__Update now</button>
    <button class="act" onclick="act('ad-restart',{},'Restart Autodarts? A running game is interrupted.')">__I_restart__Restart Autodarts</button>
    <a class="act" id="calib" target="_blank" rel="noopener">__I_camera__Calibrate cameras<svg class="i end" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-9 9"/></svg></a>
  </div>
  <div class="head">__I_camera__Cameras</div>
  <div class="card" id="camBox">
    <div id="camList"></div>
    <div class="field"><label class="lbl" for="camSize">Resolution</label>
      <select id="camSize"></select></div>
    <button class="act" onclick="setSize()">__I_check__Use this resolution</button>
    <button class="act job" onclick="act('cam-auto',{},'Test all resolutions and pick one that works for every camera? Detection pauses for about a minute.')">__I_refresh__Find working settings automatically</button>
    <p class="hint" style="padding-top:10px">The board does this by itself when new cameras are plugged in.</p>
  </div>
  <div class="head">__I_box__Versions</div>
  <div class="card">
    <div class="field"><label class="lbl" for="verStable">Stable</label>
      <select id="verStable"><option value="">Loading versions…</option></select></div>
    <button class="act job" onclick="installVersion('verStable')">__I_download__Install stable version</button>
  </div>
  <div class="card" style="margin-top:12px">
    <div class="field"><label class="lbl" for="verBeta">Beta</label>
      <select id="verBeta"><option value="">Loading versions…</option></select></div>
    <button class="act job" onclick="installVersion('verBeta')">__I_download__Install beta version</button>
  </div>
  <p class="hint" style="padding:10px 4px 0">Sign-in, board and calibration are kept. Installing the version you already have repairs Autodarts.</p>
</div>
</section>

<section class="pane" id="p-leds">
<div class="card" id="ledNone" hidden><div class="row"><span>LED lighting is not installed on this board.</span></div></div>
<div id="ledBox" hidden>
  <div class="card">
    <div class="row"><span>LED lighting</span><label class="sw"><input type="checkbox" id="ledOn" onchange="act('leds',{on:this.checked})"><i></i></label></div>
    <div class="row"><span>Linked to Autodarts</span><b id="ledLogin"></b></div>
    <a class="act" id="ledPage" target="_blank" rel="noopener">__I_bulb__LED settings<svg class="i end" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-9 9"/></svg></a>
    <button class="act job" onclick="act('leds-login')">__I_link__Link to Autodarts account</button>
  </div>
</div>
</section>

<section class="pane" id="p-time">
<div class="card">
  <div class="row"><span>Board</span><b id="tBoard"></b></div>
  <div class="row"><span>This device</span><b id="tPhone"></b></div>
  <div class="row"><span>Time zone</span><b id="tZone"></b></div>
  <div class="row"><span>Internet time</span><b id="tNtp"></b></div>
  <button class="act" onclick="act('time',{epoch:Date.now(),tz:Intl.DateTimeFormat().resolvedOptions().timeZone})">__I_refresh__Sync time</button>
</div>
</section>

<section class="pane" id="p-network">
<div class="card">
  <div class="row"><span>Wi-Fi</span><b id="nWifi"></b></div>
  <div class="row"><span>Cable</span><b id="nCable"></b></div>
  <div class="row"><span>Address</span><b id="nIp"></b></div>
  <div id="nSaved"></div>
  <button class="act" onclick="act('wifi-new',{},'Connect the board to a different Wi-Fi?\n\nThe board leaves its Wi-Fi and opens the Wi-Fi “Autodarts-Setup”. Join it with your phone and choose the new network.')">__I_wifi__Connect to a different Wi-Fi</button>
</div>
</section>

<section class="pane" id="p-software">
<div class="card" id="swNone" hidden><div class="row"><span>This board has no board software updater.</span></div></div>
<div class="card" id="swYes" hidden>
  <div class="row"><span>Installed</span><b id="swVer"></b></div>
  <div class="row"><span>SD card image</span><b id="swImg"></b></div>
  <div class="row"><span>Status</span><b id="swState"></b></div>
  <div class="note" id="swNote" hidden></div>
  <button class="act" id="swCheck" onclick="act('sw-check')">__I_refresh__Check for updates</button>
  <button class="act" id="swGo" hidden onclick="act('sw-install',{},'Install the new board software?\n\nThe scoreboard and this page restart once (about 20 seconds). If the new version does not start, the board goes back to this one by itself.')">__I_download__<span id="swGoLbl">Install update</span></button>
</div>
<p class="hint" style="padding:10px 4px 0">The touchscreen scoreboard, this settings page and the setup Wi-Fi. Your settings and sign-ins are kept. Autodarts itself updates separately (see Autodarts).</p>
</section>

<section class="pane" id="p-system">
<div class="card">
  <div class="row"><span>Temperature</span><b id="sTemp"></b></div>
  <div class="row"><span>Memory</span><b id="sMem"></b></div>
  <div class="row"><span>Storage free</span><b id="sDisk"></b></div>
  <div class="row"><span>Running for</span><b id="sUp"></b></div>
  <div class="row"><span>System</span><b id="sOs"></b></div>
  <div class="note" id="sReboot" hidden>Restart the board to finish the last update.</div>
  <button class="act job" onclick="act('sys-update',{},'Update the system software? This takes 2–15 minutes. Keep the board plugged in.')">__I_refresh__Update system</button>
  <button class="act" onclick="act('reboot',{},'Restart the board now?')">__I_restart__Restart board</button>
  <button class="act red" onclick="act('shutdown',{},'Shut the board down? To start it again, unplug the power and plug it back in.')">__I_power__Shut down</button>
</div>
</section>

<section class="pane" id="p-remote">
<div class="head" style="margin-top:4px">__I_globe__Tailscale</div>
<div class="card" id="tsNone">
  <div class="row"><span>Tailscale</span><b>Not installed</b></div>
  <p class="hint" style="padding-bottom:12px">Optional: reach this board from anywhere – settings, Autodarts and SSH – through your own private Tailscale network. Free for personal use.</p>
  <button class="act job" onclick="act('ts-install',{},'Install Tailscale? Takes about a minute.')">__I_download__Install Tailscale</button>
</div>
<div class="card" id="tsYes" hidden>
  <div class="row"><span>Tailscale</span><b id="tsState"></b></div>
  <div class="row" id="tsIpRow"><span>Address</span><b id="tsIp"></b></div>
  <div class="row" id="tsNameRow"><span>Name</span><b id="tsName"></b></div>
  <button class="act job" id="tsUp" onclick="act('ts-up')">__I_link__Connect</button>
  <a class="act" id="tsOpen" target="_blank" rel="noopener">__I_globe__Settings through Tailscale<svg class="i end" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-9 9"/></svg></a>
  <button class="act" id="tsDown" onclick="act('ts-down',{},'Turn off Tailscale? The board is then only reachable at home.')">__I_power__Turn off</button>
  <button class="act red" id="tsOut" onclick="act('ts-logout',{},'Sign the board out of your Tailscale account?')">__I_power__Sign out</button>
  <button class="act red job" onclick="act('ts-remove',{},'Remove Tailscale from the board?')">__I_power__Remove Tailscale</button>
</div>
<div class="head">__I_terminal__SSH</div>
<div class="card">
  <div class="row"><span>SSH</span><b id="sshState"></b></div>
  <div id="sshOff">
    <div class="field"><input type="password" id="sshPw" placeholder="New password for “autodarts” (8+ characters)" autocomplete="new-password"></div>
    <button class="act" onclick="const p=document.getElementById('sshPw');act('ssh',{on:true,password:p.value}).then(()=>p.value='')">__I_key__Set password and turn on SSH</button>
  </div>
  <div id="sshOnBox">
    <div class="row"><span>Log in with</span><b id="sshCmd"></b></div>
    <button class="act" onclick="act('ssh',{on:false},'Turn off SSH?')">__I_power__Turn off SSH</button>
  </div>
</div>
</section>

<section class="pane" id="p-logs">
<div class="card">
  <div class="field"><select id="logWhat" aria-label="Log"><option value="autodarts">Autodarts</option><option value="leds">LED lighting</option>
    <option value="updates">Automatic updates</option><option value="setup">Wi-Fi and setup</option><option value="tailscale">Tailscale</option><option value="system">System warnings</option></select></div>
  <button class="act" onclick="showLog()">__I_eye__Show</button>
  <button class="act" onclick="saveLog()">__I_download__Download</button>
  <pre id="logBox" hidden></pre>
</div>
</section>
</main></div>
<div class="toast" id="toast" hidden></div>
<script>
const $=id=>document.getElementById(id);let S=null,got=0,timer=null,toastT=null,verList='';
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const link=t=>esc(t).replace(/https?:\/\/[^\s<]+/g,u=>'<a href="'+u+'" target="_blank" rel="noopener">'+u+'</a>');
const clock=s=>new Date(s).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});
function toast(msg,bad){const t=$('toast');if(!msg){t.hidden=true;return}t.textContent=msg;t.className='toast'+(bad?' bad':'');t.hidden=false;
  clearTimeout(toastT);toastT=setTimeout(()=>t.hidden=true,bad?9000:5000)}
async function act(action,body,ask){
  if(ask&&!confirm(ask)){poll();return}
  toast('One moment…');let r;
  try{const x=await fetch('/settings/do',{method:'POST',headers:{'Content-Type':'application/json','X-Autodarts':'1'},
    body:JSON.stringify(Object.assign({action},body||{}))});r=await x.json()}catch(e){r={ok:false,msg:'The board did not answer.'}}
  toast(r.msg,!r.ok);poll()}
function set(id,v,cls){const e=$(id);e.textContent=v;e.className=cls||''}
function state(id,on,yes,no){$(id).innerHTML='<span class="dot '+(on?'on':'off')+'"></span>'+esc(on?yes:no)}
function check(id,v){const e=$(id);if(document.activeElement!==e)e.checked=!!v}
function dur(s){const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return d?d+' d '+h+' h':h?h+' h '+m+' min':m+' min'}
const major=v=>parseInt(v,10)||0;
function versions(a){
  const av=a.available||{},key=JSON.stringify([av.stable,av.beta,a.version]);if(key===verList)return;verList=key;
  const opt=(v,i)=>'<option value="'+esc(v)+'">'+esc(v)+(i===0?'  ·  newest':'')+(v===a.version?'  ·  installed':'')+
    (major(v)<3?'  ·  no phone setup':'')+'</option>';
  for(const [id,list] of [['verStable',av.stable],['verBeta',av.beta]]){
    const sel=$(id),keep=sel.dataset.touched?sel.value:'';
    if(!av.checked){continue}
    if(!list||!list.length){sel.innerHTML='<option value="">No versions found</option>';continue}
    sel.innerHTML=list.map(opt).join('');sel.value=keep||list[0];if(!sel.value)sel.selectedIndex=0}}
function installVersion(id){const v=$(id).value;if(!v||!S)return;
  const same=v===S.autodarts.version,old=major(v)<3;
  act('ad-install',{version:v},(same?'Reinstall Autodarts '+v+'?':'Install Autodarts '+v+'?')+
    (old?'\n\nVersions before 3 cannot be set up from the phone page. Board setup then happens on :3180.':'')+
    '\n\nYour sign-in, board and calibration are kept.')}
let camKey='';
function cams(c){
  $('camBox').hidden=!c;if(!c)return;
  const rows=c.names.map((n,i)=>{const f=c.live[i];const good=f!=null&&f>=c.target*0.6;
    return '<div class="row"><span>Camera '+(i+1)+'</span><b><span class="dot '+(good?'on':'off')+'"></span>'+(f==null?'—':Math.round(f)+' fps')+'</b></div>'}).join('')
    ||'<div class="row"><span>No cameras selected</span></div>';
  if($('camList').dataset.h!==rows){$('camList').innerHTML=rows;$('camList').dataset.h=rows}
  const key=JSON.stringify([c.modes,c.size]);if(key===camKey)return;camKey=key;const sel=$('camSize');if(document.activeElement===sel)return;
  sel.innerHTML=c.modes.map(m=>'<option value="'+m+'">'+m.replace('x','×')+(m===c.size?'  ·  in use':'')+'</option>').join('');
  sel.value=c.size}
function setSize(){const v=$('camSize').value;if(v)act('cam-size',{size:v})}
function render(){
  if(!S)return;const a=S.autodarts,sy=S.system,j=S.job,host=location.hostname;
  $('conn').textContent=(sy.wifi&&sy.wifi!=='autodarts-setup'?sy.wifi+' · ':'')+(sy.ips[0]||host);
  $('adNone').hidden=a.installed;$('adYes').hidden=!a.installed;
  if(a.installed){set('adVer',a.version+(a.track==='beta'?' beta':''));state('adRun',a.running,'Running','Stopped');check('adAuto',a.autoUpdate);versions(a);cams(a.cams)}
  $('calib').href='http://'+host+':3180';
  $('ledBox').hidden=!S.leds;$('ledNone').hidden=!!S.leds;
  if(S.leds){check('ledOn',S.leds.on);state('ledLogin',S.leds.signedIn,'Yes','No');$('ledPage').href='http://'+host+':8080';$('ledPage').hidden=!S.leds.on}
  const board=(S.now+(Date.now()-got)/1000)*1000,diff=Math.abs(board-Date.now())/1000;
  set('tBoard',clock(board),diff>5?'bad':'');set('tPhone',clock(Date.now()));set('tZone',sy.tz);state('tNtp',sy.ntp,'Synced','Not synced');
  set('nWifi',sy.wifi==='autodarts-setup'?'Setup Wi-Fi open':(sy.wifi||'Not connected'));set('nCable',sy.cable?'Connected':'—');set('nIp',sy.ips.join(', ')||'—');
  const saved=sy.saved.map(w=>'<div class="row"><span>'+esc(w.name)+(w.active?' <span class="small">· in use</span>':'')+'</span>'+
    '<button class="mini" data-n="'+esc(w.name)+'" data-warn="'+(w.active&&!sy.cable?1:'')+'" onclick="forget(this)">Forget</button></div>').join('');
  if($('nSaved').dataset.h!==saved){$('nSaved').innerHTML=saved;$('nSaved').dataset.h=saved}
  set('sTemp',sy.temp+' °C',sy.temp>75?'bad':'');set('sMem',sy.memUsed+' / '+sy.memTotal+' MB');set('sDisk',sy.diskFree+' / '+sy.diskTotal+' GB');
  set('sUp',dur(sy.uptime));set('sOs',sy.os);$('sReboot').hidden=!sy.rebootNeeded;
  const ts=S.tailscale;$('tsNone').hidden=!!ts;$('tsYes').hidden=!ts;
  if(ts){const on=ts.state==='Running',login=ts.state==='NeedsLogin'||ts.state==='NoState';
    state('tsState',on,'Connected',login?'Not signed in':'Off');$('tsIp').textContent=ts.ips.join(', ');$('tsName').textContent=ts.name;
    $('tsIpRow').hidden=!(on&&ts.ips.length);$('tsNameRow').hidden=!(on&&ts.name);$('tsUp').hidden=on;
    $('tsUp').lastChild.textContent=login?'Sign in to Tailscale':'Turn on';
    $('tsOpen').hidden=!(on&&ts.ips.length);if(ts.ips.length)$('tsOpen').href='http://'+ts.ips[0]+'/settings';
    $('tsDown').hidden=!on;$('tsOut').hidden=login}
  software(S.boardsw);
  state('sshState',sy.ssh,'On','Off');$('sshOff').hidden=sy.ssh;$('sshOnBox').hidden=!sy.ssh;
  $('sshPw').placeholder='New password for “'+S.user+'” (8+ characters)';set('sshCmd','ssh '+S.user+'@'+host);
  $('jobBox').hidden=!j;
  document.querySelectorAll('.job').forEach(b=>b.disabled=!!(j&&j.running));
  if(j){$('jobName').textContent=j.name;$('jobBar').hidden=!j.running;
    $('jobState').innerHTML=j.running?'Working…':(j.ok?'<span class="ok">Done</span>':'<span class="bad">Did not work</span>');$('jobClose').hidden=j.running;
    const p=$('jobLog'),end=p.scrollHeight-p.scrollTop-p.clientHeight<40,h=j.lines.map(link).join('\n');
    if(p.dataset.h!==h){p.innerHTML=h;p.dataset.h=h;if(end)p.scrollTop=p.scrollHeight}}
}
const SW_BUSY=['downloading','installing','restarting'];
function swBusy(s){return !!s&&SW_BUSY.includes(s.phase)&&S.now-(s.started||0)<1800}
function swText(s){const t=S.now;
  if(swBusy(s))return [s.phase==='downloading'?'Downloading '+s.target+' · '+(s.progress||0)+' %':s.phase==='installing'?'Installing '+s.target+'…':'Restarting…','',''];
  if(['done','failed'].includes(s.phase)&&t-(s.finished||0)<600&&s.message)return [s.message,s.detail||'',s.phase==='done'?'ok':'bad'];
  if(s.available)return ['Version '+s.latest+' is ready',s.notes||'','ok'];
  if(s.needs_image)return ['Version '+s.latest+' needs a newer SD card image','Flash the newest image from GitHub to get it.','bad'];
  if(s.error)return ['Could not check',s.error,'bad'];
  if(s.note)return [s.note,'',''];
  if(s.checked&&s.latest)return ['Up to date','','ok'];
  return ['Not checked yet','','']}
function software(s){$('swNone').hidden=!!s;$('swYes').hidden=!s;if(!s)return;
  set('swVer',s.current||'—');set('swImg',s.image||'—');const [txt,note,cls]=swText(s),busy=swBusy(s);
  set('swState',txt,cls);$('swNote').hidden=!note;$('swNote').textContent=note;
  $('swCheck').disabled=busy;$('swGo').hidden=!(s.available&&!busy);$('swGoLbl').textContent='Install version '+(s.latest||'')}
function forget(b){act('wifi-forget',{name:b.dataset.n},'Forget the Wi-Fi “'+b.dataset.n+'”?'+(b.dataset.warn?'\n\nThe board is using it right now: it goes offline and opens “Autodarts-Setup”.':''))}
['verStable','verBeta'].forEach(id=>$(id).onchange=e=>e.target.dataset.touched=1);
async function poll(){clearTimeout(timer);
  try{const r=await fetch('/settings/state.json',{cache:'no-store'});S=await r.json();got=Date.now()}
  catch(e){$('conn').textContent='Board not reachable…';
    if(!(S&&swBusy(S.boardsw)))toast('The board is not answering – is it plugged in?',true)}  // not while it updates itself
  render();timer=setTimeout(poll,S&&((S.job&&S.job.running)||swBusy(S.boardsw))?2000:8000)}
setInterval(()=>{if(S)render()},1000);
async function getLog(){const w=$('logWhat').value;const r=await fetch('/settings/log?what='+w,{cache:'no-store'});return [w,await r.text()]}
async function showLog(){const b=$('logBox');b.hidden=false;b.textContent='…';const [,t]=await getLog();b.textContent=t;b.scrollTop=b.scrollHeight}
async function saveLog(){const [w,t]=await getLog();const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([t],{type:'text/plain'}));
  a.download='autodarts-board-'+w+'-log.txt';a.click()}
const PANES=['autodarts','leds','time','network','system','software','remote','logs'];
function menu(open){$('side').classList.toggle('open',open);$('scrim').classList.toggle('open',open)}
function go(){let p=location.hash.slice(1);if(!PANES.includes(p))p='autodarts';
  document.querySelectorAll('.pane').forEach(x=>x.classList.toggle('on',x.id==='p-'+p));
  document.querySelectorAll('.side nav a').forEach(a=>{const on=a.getAttribute('href')==='#'+p;a.classList.toggle('on',on);if(on)$('title').textContent=a.textContent});
  menu(false);scrollTo(0,0)}
addEventListener('hashchange',go);go();
poll();
</script></body></html>"""
