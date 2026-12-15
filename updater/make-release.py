#!/usr/bin/env python3
"""Packs the board software into one release that boards install with their Update button.

    py updater/make-release.py 1.0.1 --notes "Smoother scroll wheel"
    (on Linux/macOS: python3 updater/make-release.py ...)

Makes dist/<version>/ with two files. Upload BOTH to a new GitHub release (tag v<version>, not marked
as pre-release): boards ask for release.json of the newest release and then download the package.

  --min-image YYYY-MM-DD   oldest SD card image this release works on (default below). Raise it only when
                           the release needs something an older image does not have; boards with an
                           older image then show "needs a newer SD card image" instead of updating.

Only the files listed here go in - never sign-ins, last games or logs from the computer it is made on.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MIN_IMAGE = "2026-12-14"   # the first SD card image with the updater

# (folder, files or patterns) - nothing else is packed
FILES = [
    ("updater", ["autodarts-btt-update.py", "autodarts-btt-check.service", "autodarts-btt-check.timer",
                 "autodarts-btt-install.service", "sudoers-autodarts-btt"]),
    ("scoreboard", ["start.py", "scoreboard.py"]),
    ("scoreboard/sb", ["*.py"]),
    ("scoreboard/fonts", ["*.otf", "LICENSE-Inter.txt"]),
    ("scoreboard/boot", ["init.sh", "screen.sh", "show-splash.sh", "splash.py", "splash.bgr", "splash-bar.bgr",
                         "splash-bar.txt", "preload.py", "make_preload.py", "dhcp-delay.sh", "boot-times.sh",
                         "scoreboard.service", "scoreboard-splash.service", "scoreboard-cpu-normal.service",
                         "scoreboard-cpu-normal.timer", "90-scoreboard-dhcp-delay.rules"]),
    ("wifi-portal", ["portal.py", "maintenance.py", "autodarts-wifi-portal.service"]),
    ("auto-update", ["autodarts-auto-update", "autodarts-update.service", "autodarts-update.timer", "install.sh"]),
]
RUNNABLE = re.compile(r"(\.sh|autodarts-auto-update|autodarts-btt-update\.py)$")
BINARY = (".bgr", ".otf", ".png", ".jpg")
NEVER = re.compile(r"(secrets|last_game|live-log|config\.json|\.log$|__pycache__)")


def collect() -> list:
    """[(name in the package, path on this computer)]"""
    import glob
    out = [("install.sh", os.path.join(ROOT, "updater", "install-release.sh"))]
    for folder, patterns in FILES:
        for pat in patterns:
            found = sorted(glob.glob(os.path.join(ROOT, folder, pat)))
            if not found:
                sys.exit(f"missing: {folder}/{pat}")
            out += [(f"{folder}/{os.path.basename(p)}", p) for p in found]
    for name, _ in out:
        if NEVER.search(name):
            sys.exit(f"refusing to pack a personal or generated file: {name}")
    return out


def add(tar: tarfile.TarFile, name: str, data: bytes, mode: int, when: int) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = len(data), mode, when
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    tar.addfile(info, io.BytesIO(data))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="e.g. 1.0.1")
    ap.add_argument("--min-image", default=DEFAULT_MIN_IMAGE)
    ap.add_argument("--notes", default="", help="one line about what is new (shown on the boards)")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", a.version):
        sys.exit("version must look like 1.0.1")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.min_image):
        sys.exit("--min-image must look like 2026-12-14")

    files = collect()
    when = int(time.time())
    name = f"autodarts-btt-{a.version}.tar.gz"
    out_dir = os.path.join(a.out, a.version)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name)
    dirs = set()
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        add(tar, "VERSION", (a.version + "\n").encode(), 0o644, when)
        for arc, src in files:
            parts = arc.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                d = "/".join(parts[:i])
                if d not in dirs:
                    dirs.add(d)
                    info = tarfile.TarInfo(d)
                    info.type, info.mode, info.mtime, info.uid, info.gid = tarfile.DIRTYPE, 0o755, when, 0, 0
                    tar.addfile(info)
            data = open(src, "rb").read()
            if not arc.endswith(BINARY):
                data = data.replace(b"\r\n", b"\n")   # Linux line ends, whatever this computer uses
                if b"\r" in data:
                    sys.exit(f"stray carriage return in {arc}")
            add(tar, arc, data, 0o755 if RUNNABLE.search(arc) else 0o644, when)
    blob = open(path, "rb").read()
    info = {"version": a.version, "file": name, "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob),
            "min_image": a.min_image, "notes": a.notes.strip(), "date": datetime.date.today().isoformat()}
    with open(os.path.join(out_dir, "release.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(info, f, indent=1)
    print(f"{len(files) + 1} files, {len(blob) / 1e6:.1f} MB")
    print(f"Upload both to a GitHub release named v{a.version}:")
    print(f"  {path}")
    print(f"  {os.path.join(out_dir, 'release.json')}")


if __name__ == "__main__":
    main()
