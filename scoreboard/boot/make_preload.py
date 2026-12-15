#!/usr/bin/env python3
"""Records which parts of which files the scoreboard reads while it starts, for preload.py.
Run as root on the Pi:  sudo python3 make_preload.py  (restarts the scoreboard with an empty disk cache)."""
import ctypes, ctypes.util, glob, mmap, os, subprocess, sys, time

OUT = "/opt/scoreboard-splash/preload.list"
OUT_LATER = "/opt/scoreboard-splash/preload-later.list"  # read at boot last: the connection libraries
OUT_NET = "/opt/scoreboard-splash/preload-net.list"  # the network services, read after the scoreboard's
NET_PROGRAMS = ("NetworkManager", "wpa_supplicant", "dbus-daemon")
# NetworkManager add-ons that are switched off (setup-max.sh) and what only they use
NET_SKIP = ("libnm-device-plugin-wwan", "libnm-device-plugin-bluetooth", "libnm-device-plugin-adsl",
            "libnm-device-plugin-team", "libnm-wwan", "libmm-glib", "libbluetooth", "libteamdctl", "libjansson")
PAGE = os.sysconf("SC_PAGE_SIZE")
# the scoreboard program: the folder above this one (/opt/autodarts-btt/current/scoreboard on the board)
PROGRAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/"
libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
libc.mmap.restype = ctypes.c_void_p
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]


def resident(path):
    """Page ranges of the file that are in memory: [(first_page, pages), ...]"""
    try:
        size = os.path.getsize(path)
        if size == 0:
            return []
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return []
    try:
        addr = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, fd, 0)
        if addr in (None, ctypes.c_void_p(-1).value):
            return []
        n = (size + PAGE - 1) // PAGE
        vec = ctypes.create_string_buffer(n)
        ok = libc.mincore(addr, size, vec) == 0
        libc.munmap(addr, size)
        if not ok:
            return []
    finally:
        os.close(fd)
    ranges, start = [], None
    for i, b in enumerate(vec.raw):
        if b & 1:
            if start is None:
                start = i
        elif start is not None:
            ranges.append([start, i - start]); start = None
    if start is not None:
        ranges.append([start, n - start])
    merged = []  # close gaps of up to 8 pages: one larger read is cheaper than two
    for r in ranges:
        if merged and r[0] - (merged[-1][0] + merged[-1][1]) <= 8:
            merged[-1][1] = r[0] + r[1] - merged[-1][0]
        else:
            merged.append(r)
    return merged


CUR = os.path.dirname(PROGRAM.rstrip("/"))  # /opt/autodarts-btt/current
REAL_CUR = os.path.realpath(CUR)


def mapped_pages(pid):
    """Pages of mapped files (programs, libraries) that this process has touched: {path: {page, ...}}"""
    found = {}
    with open(f"/proc/{pid}/pagemap", "rb") as pm:
        for line in open(f"/proc/{pid}/maps"):
            p = line.split()
            if len(p) < 6 or not p[5].startswith("/") or not os.path.isfile(p[5]):
                continue
            if p[5].startswith(REAL_CUR + "/"):  # the Rust program: by the "current" path (still right after an update)
                p[5] = CUR + p[5][len(REAL_CUR):]
            lo, hi = (int(x, 16) for x in p[0].split("-"))
            first_page = int(p[2], 16) // PAGE
            n = (hi - lo) // PAGE
            pm.seek(lo // PAGE * 8)
            data = pm.read(n * 8)
            size_pages = (os.path.getsize(p[5]) + PAGE - 1) // PAGE
            pages = found.setdefault(p[5], set())
            for i in range(len(data) // 8):
                entry = int.from_bytes(data[i * 8:i * 8 + 8], "little")
                if entry >> 63 & 1 and first_page + i < size_pages:
                    pages.add(first_page + i)
    return found


def read_files():
    """Files the scoreboard reads (not maps): Python modules, fonts, settings."""
    files = set()
    for pattern in ("/usr/lib/python3*/**/*", "/usr/lib/python3/dist-packages/**/*",
                    PROGRAM + "**/*", "/usr/share/fonts/**/*",
                    "/usr/share/zoneinfo/**/*", "/etc/*"):
        for f in glob.glob(pattern, recursive=True):
            if os.path.isfile(f) and not os.path.islink(f) and not f.endswith(".so") and ".so." not in f:
                files.add(f)
    return files


def to_ranges(pages):
    ranges = []
    for i in sorted(pages):
        if ranges and i - (ranges[-1][0] + ranges[-1][1]) <= 8:
            ranges[-1][1] = i + 1 - ranges[-1][0]
        else:
            ranges.append([i, 1])
    return ranges


def snapshot(pid):
    """{path: {page, ...}} of everything the scoreboard has read so far"""
    found = {f: pages for f, pages in mapped_pages(pid).items() if pages}
    for f in read_files():
        if f not in found:
            pages = {a + i for a, n in resident(f) for i in range(n)}
            if pages:
                found[f] = pages
    return found


def net_snapshot(skip_pages):
    """Pages the network services use (they keep running, so what they have touched is still mapped)."""
    found = {}
    for name in NET_PROGRAMS:
        pids = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True).stdout.split()
        for pid in pids:
            for f, pages in mapped_pages(pid).items():
                if any(k in f for k in NET_SKIP):
                    continue
                found.setdefault(f, set()).update(pages - skip_pages.get(f, set()))
    lines, size = [], 0
    for f in sorted(found):
        for a, n in to_ranges(found[f]):
            lines.append(f"{a * PAGE} {n * PAGE} {f}")
            size += n * PAGE
    with open(OUT_NET + ".new", "w") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(OUT_NET + ".new", OUT_NET)
    print(f"network services {size / 1e6:.1f} MB (preloaded after the scoreboard's)")


def main():
    subprocess.run(["systemctl", "stop", "scoreboard"], check=True)
    subprocess.run(["sync"])
    open("/proc/sys/vm/drop_caches", "w").write("3\n")
    subprocess.run(["systemctl", "start", "--no-block", "scoreboard"], check=True)
    t0 = time.monotonic()
    pid = "0"
    for _ in range(600):  # "active" = it reported its first picture (Type=notify)
        time.sleep(0.02)
        show = subprocess.run(["systemctl", "show", "scoreboard", "-p", "ActiveState", "-p", "MainPID"],
                              capture_output=True, text=True).stdout
        if "ActiveState=active" in show:
            pid = show.split("MainPID=")[1].split()[0]
            break
    print(f"first picture after {time.monotonic() - t0:.1f} s")
    first = snapshot(pid)          # what the first picture needs
    time.sleep(5)
    later = snapshot(pid)          # plus the online connection, started right after it
    order = (CUR + "/scoreboard-rs/", "/usr/bin/python3", "/usr/lib/aarch64-linux-gnu/ld-", "/usr/lib/aarch64-linux-gnu/libc.",
             "/usr/lib/python3.", PROGRAM, "/usr/lib/python3/dist-packages/pygame",
             "/usr/lib/aarch64-linux-gnu/", "/usr/share/fonts/", "/usr/lib/python3/dist-packages/")
    def rank(f):
        return next((i for i, p in enumerate(order) if f.startswith(p)), len(order)), f
    sizes = []
    for path, part in ((OUT, first), (OUT_LATER, {f: later[f] - first.get(f, set()) for f in later})):
        lines, size = [], 0
        for f in sorted(part, key=rank):
            for a, n in to_ranges(part[f]):
                lines.append(f"{a * PAGE} {n * PAGE} {f}")
                size += n * PAGE
        with open(path + ".new", "w") as fh:
            fh.write("\n".join(lines) + "\n")
        os.replace(path + ".new", path)
        sizes.append(size)
    print(f"first picture {sizes[0] / 1e6:.1f} MB (preloaded at boot), after it {sizes[1] / 1e6:.1f} MB")
    return first


if __name__ == "__main__":
    net_snapshot(main())
