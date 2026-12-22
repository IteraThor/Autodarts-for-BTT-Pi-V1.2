#!/usr/bin/env python3
"""Updates this board's own software (touchscreen scoreboard, setup portal, boot picture, ...) from the
releases on GitHub - without a new SD card image. Autodarts itself has its own updater.

  autodarts-btt-update.py check                 is a newer version out? (daily, and the "Check" buttons)
  autodarts-btt-update.py install [--force]     download, install, switch over; back to the old one if
                                                the new one does not start (the "Update" buttons)
  autodarts-btt-update.py status                what the buttons show (JSON)
  Both take --source URL: where release.json and the package are (for testing; default GitHub).

Every version gets its own folder in /opt/autodarts-btt/releases; /opt/autodarts-btt/current points at the
one in use. Settings, sign-ins and Wi-Fi live elsewhere and are never touched. Runs as root (its own
systemd services: the scoreboard and the settings page only start those). Uses only Python's own library.
"""
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

REPO = "IteraThor/Autodarts-for-BTT-Pi-V1.2"
SOURCE = f"https://github.com/{REPO}/releases/latest/download/"   # always the newest published release
BASE = "/opt/autodarts-btt"
RELEASES = BASE + "/releases"
CURRENT = BASE + "/current"
ETC = "/etc/autodarts-btt"
SOURCE_FILE = ETC + "/source"        # only for testing: another address than GitHub
IMAGE_FILE = ETC + "/image"          # date of the SD card image this board started from
SETUP_FILE = ETC + "/setup"          # "script <board>": set up by setup-autodarts.sh, not from an image
STATE_DIR = "/var/lib/autodarts-btt"
STATE = STATE_DIR + "/update.json"   # what the buttons show (readable by everyone)
LOCK = "/run/autodarts-btt-update.lock"
NEEDED = ("VERSION", "install.sh", "updater/autodarts-btt-update.py", "scoreboard/start.py",
          "scoreboard/scoreboard.py", "wifi-portal/portal.py")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def say(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def vkey(v: str) -> tuple:
    return tuple(int(x) for x in v.split(".")) if v and VERSION_RE.match(v) else (-1,)


def read(path: str, default: str = "") -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


def current_version() -> str:
    return read(CURRENT + "/VERSION")


def image_date() -> str:
    d = read(IMAGE_FILE)
    return d if DATE_RE.match(d) else ""


def from_script() -> bool:
    """Set up by setup-autodarts.sh (BTT or Raspberry Pi) instead of our SD card image: no fast-boot
    pieces, so min_image (what a newer image brings) does not apply."""
    return read(SETUP_FILE).startswith("script") and not image_date()


def load_state() -> dict:
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
            return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(**changes) -> dict:
    s = load_state()
    s.update(changes)
    s.update(current=current_version(), image=image_date())
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, STATE)
    return s


def source(arg: str = "") -> str:
    url = arg or read(SOURCE_FILE) or SOURCE
    return url if url.endswith("/") else url + "/"


def fetch(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "autodarts-btt-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------------------------------- check
def check(src: str = "") -> dict:
    """Ask for the newest release. Never raises: the result (or the reason) goes into the state file."""
    cur = current_version()
    try:
        info = json.loads(fetch(source(src) + "release.json").decode("utf-8"))
        ver, min_image = str(info.get("version", "")), str(info.get("min_image", ""))
        if not VERSION_RE.match(ver) or not re.match(r"^[\w.+-]+\.tar\.gz$", str(info.get("file", ""))) \
                or not re.match(r"^[0-9a-f]{64}$", str(info.get("sha256", ""))):
            raise ValueError("release.json is not complete")
    except urllib.error.HTTPError as e:
        if e.code == 404:  # nothing published yet
            return save_state(checked=time.time(), latest="", available=False, needs_image=False, error="",
                              notes="", note="No updates published yet.")
        return save_state(checked=time.time(), error=f"The update server answered with error {e.code}.")
    except urllib.error.URLError:
        return save_state(checked=time.time(), error="The board is not online.")
    except (OSError, ValueError) as e:
        return save_state(checked=time.time(), error=f"Could not check ({e}).")
    newer = vkey(ver) > vkey(cur)
    fits = not min_image or from_script() or (image_date() or "0000-00-00") >= min_image
    return save_state(checked=time.time(), latest=ver, notes=str(info.get("notes", ""))[:300], min_image=min_image,
                      available=newer and fits, needs_image=newer and not fits, error="", note="", release=info)


# ------------------------------------------------------------------------------------------ install
def systemd(*args, timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=timeout)


def prop(unit: str, name: str) -> str:
    return systemd("show", unit, "-p", name, "--value").stdout.strip()


def screen_mode() -> bool:
    """The touchscreen scoreboard runs on this board (a screen was connected at boot)."""
    return systemd("is-enabled", "-q", "scoreboard.service").returncode == 0 and \
        subprocess.run(["sh", "/opt/scoreboard-splash/screen"]).returncode == 0


def restart_and_check() -> str:
    """Restart what runs from the release folder; "" when it all came up, else what failed."""
    units = ["autodarts-wifi-portal.service"] + (["scoreboard.service"] if screen_mode() else [])
    failed = []
    for u in units:  # waits until started (the scoreboard: until its first picture is on the screen)
        try:
            if systemd("restart", u, timeout=60).returncode != 0:
                failed.append(u)
        except subprocess.TimeoutExpired:
            failed.append(u)
    # systemd counts automatic restarts after a crash (a restart by hand sets the count back to 0)
    started = {u: prop(u, "NRestarts") for u in units}
    time.sleep(10)   # and still running a little later, without having crashed in between
    for u in units:
        if u in failed or prop(u, "ActiveState") != "active" or prop(u, "NRestarts") != started[u]:
            return u.replace("autodarts-wifi-portal.service", "setup portal").replace(".service", "")
    return ""


def run_install_script(folder: str, previous: str) -> None:
    log = f"{STATE_DIR}/install-{os.path.basename(folder)}.log"
    with open(log, "w") as out:
        p = subprocess.run(["bash", folder + "/install.sh"], cwd=folder, stdout=out, stderr=subprocess.STDOUT,
                           env=dict(os.environ, PREVIOUS_VERSION=previous), timeout=600)
    if p.returncode != 0:
        raise RuntimeError(f"its setup step stopped (see {log})")


def switch_to(folder: str) -> None:
    """Point "current" at folder in one step (never a moment without a working version)."""
    tmp = BASE + "/.current.new"
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(os.path.relpath(folder, BASE), tmp)
    os.replace(tmp, CURRENT)


def download(info: dict, src: str) -> str:
    url, want, size = source(src) + info["file"], info["sha256"], int(info.get("size") or 0)
    path = f"{STATE_DIR}/download.tar.gz"
    h, got = hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": "autodarts-btt-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
        while True:
            block = r.read(256 * 1024)
            if not block:
                break
            f.write(block)
            h.update(block)
            got += len(block)
            if size:
                save_state(phase="downloading", progress=min(99, got * 100 // size))
    if h.hexdigest() != want or (size and got != size):
        os.remove(path)
        raise RuntimeError("the download was damaged (checksum does not match) - please try again")
    return path


def unpack(archive: str, version: str) -> str:
    folder = f"{RELEASES}/{version}"
    tmp = folder + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    with tarfile.open(archive, "r:gz") as t:
        t.extractall(tmp, filter="data")   # nothing may land outside the folder
    missing = [n for n in NEEDED if not os.path.isfile(f"{tmp}/{n}")]
    if missing or read(tmp + "/VERSION") != version:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("the package is incomplete" + (f" ({', '.join(missing)})" if missing else ""))
    os.chmod(tmp, 0o755)
    if os.path.isdir(folder) and os.path.realpath(CURRENT) != folder:
        shutil.rmtree(folder)
    if os.path.isdir(folder):   # reinstalling the version in use: keep it until the new copy is in place
        os.rename(folder, folder + ".old")
    os.rename(tmp, folder)
    shutil.rmtree(folder + ".old", ignore_errors=True)
    # compiled once here (the scoreboard runs as a normal user and could not save it): faster starts
    subprocess.run([sys.executable, "-m", "compileall", "-q", folder], capture_output=True)
    return folder


def tidy(keep: set) -> None:
    """Keep the version in use and the one before it; remove older ones."""
    for name in os.listdir(RELEASES):
        if name not in keep:
            shutil.rmtree(f"{RELEASES}/{name}", ignore_errors=True)
    for f in os.listdir(STATE_DIR):
        if f.startswith("install-") and f[8:-4] not in keep:
            os.remove(f"{STATE_DIR}/{f}")


def install(src: str = "", force: bool = False) -> int:
    s = check(src)
    if s.get("error") or not s.get("latest"):
        say(s.get("error") or s.get("note") or "Nothing to install.")
        return 1
    if s.get("needs_image"):
        save_state(phase="failed", message=f"Version {s['latest']} needs a newer SD card image.", detail="",
                   finished=time.time())
        say("This update needs a newer SD card image.")
        return 0   # nothing broke: the board says what to do
    if not s.get("available") and not force:
        say(f"Already up to date ({s.get('current')}).")
        save_state(phase="idle")
        return 0
    info, ver = s["release"], s["latest"]
    previous = current_version()
    prev_folder = os.path.realpath(CURRENT) if previous else ""
    save_state(phase="downloading", progress=0, target=ver, message="", detail="", started=time.time())
    try:
        say(f"Downloading {ver}")
        archive = download(info, src)
        save_state(phase="installing", progress=100)
        say("Unpacking")
        folder = unpack(archive, ver)
        os.remove(archive)
    except (OSError, RuntimeError, tarfile.TarError, ValueError) as e:
        save_state(phase="failed", message=f"Update to {ver} did not work.", detail=str(e), finished=time.time())
        say(f"Stopped: {e}")
        return 1

    say(f"Switching from {previous or 'nothing'} to {ver}")
    switch_to(folder)
    problem = ""
    try:
        run_install_script(folder, previous)
        save_state(phase="restarting")
        problem = restart_and_check()
        if problem:
            problem = f"the {problem} did not start"
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        problem = str(e)
    if not problem:
        tidy({ver, os.path.basename(prev_folder)} if prev_folder else {ver})
        save_state(phase="done", message=f"Updated to {ver}.", detail="", available=False, needs_image=False,
                   finished=time.time(), previous=previous)
        say(f"Done: {ver} runs.")
        return 0

    say(f"Problem: {problem}")
    # Nothing else to go back to: no version before, or the same version installed again (its folder is
    # the one just installed - going back must never delete it)
    if not prev_folder or not os.path.isdir(prev_folder) or os.path.realpath(prev_folder) == os.path.realpath(folder):
        save_state(phase="failed", message=f"Update to {ver} did not work.", detail=f"Reason: {problem}.",
                   finished=time.time())
        return 1
    say(f"Going back to {previous}")
    switch_to(prev_folder)
    try:
        run_install_script(prev_folder, ver)
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        say(f"Going back: {e}")
    restart_and_check()
    shutil.rmtree(folder, ignore_errors=True)
    save_state(phase="failed", message=f"Update to {ver} did not work: back on {previous}.",
               detail=f"Reason: {problem}.", finished=time.time(), available=True)
    return 1


def main() -> int:
    args = sys.argv[1:]
    src = ""
    if "--source" in args:
        i = args.index("--source")
        src = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    what = args[0] if args else "status"
    if what == "status":
        print(json.dumps(dict(load_state(), current=current_version(), image=image_date()), indent=1))
        return 0
    if os.geteuid() != 0:
        print("Please run as root.", file=sys.stderr)
        return 1
    os.makedirs(STATE_DIR, exist_ok=True)
    os.makedirs(RELEASES, exist_ok=True)
    with open(LOCK, "w") as lock:
        for _ in range(60 if what == "install" else 1):  # an update waits for a check to finish
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(1)
        else:
            say("Another update run is busy.")
            return 1
        if what == "check":
            s = check(src)
            say(s.get("error") or s.get("note") or f"current {s.get('current') or '-'}, newest {s.get('latest')}"
                + (" - update available" if s.get("available") else "")
                + (" - needs a newer image" if s.get("needs_image") else ""))
            return 0
        if what == "install":
            try:
                return install(src, force="--force" in args)
            except Exception as e:  # noqa: BLE001 - the buttons must always see an end
                save_state(phase="failed", message="The update stopped.", detail=str(e), finished=time.time())
                raise
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
