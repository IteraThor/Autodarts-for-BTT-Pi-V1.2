"""Starts the scoreboard.

On the board it runs twice at boot, on purpose:
- the boot itself (boot/init.sh) starts it right after the start screen picture, ~3 s before the rest of
  the system is up (SCOREBOARD_EARLY=1; its process number is in /dev/.scoreboard-early);
- then systemd starts scoreboard.service as usual. Its first step (boot/adopt.sh, as root) moves that
  early scoreboard into the service, and this file only keeps watch on it: the service is "started", a
  stop or restart ends it, and if it stops by itself the service restarts a normal one.
"""
import os
import sys

EARLY_PID = "/dev/.scoreboard-early"  # /dev: the one place that keeps a file from before systemd


def early_scoreboard() -> int:
    """The process number of the scoreboard the boot started, if it still runs; else 0."""
    try:
        with open(EARLY_PID) as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read()
            return pid if pid != os.getpid() and (b"start.py" in cmd or b"scoreboard-rs" in cmd) else 0
    except (OSError, ValueError):
        return 0


def keep_watch(pid: int) -> None:
    """systemd's start while the early scoreboard runs: say "started", wait until it ends."""
    import select
    import socket
    addr = os.environ.get("NOTIFY_SOCKET", "")
    if addr:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.connect("\0" + addr[1:] if addr.startswith("@") else addr)
                s.sendall(b"READY=1\nSTATUS=Scoreboard started at boot")
        except OSError:
            pass
    print(f"Scoreboard started by the boot (process {pid}): kept as this service", flush=True)
    try:
        fd = os.pidfd_open(pid)
        select.select([fd], [], [])  # returns when it has ended
    except OSError:  # already gone
        pass
    print("Scoreboard ended: the service starts it again", flush=True)
    sys.exit(1)


class _Held:
    """stdout/stderr of the early scoreboard until it is part of the service: kept in memory, then sent
    on to the system log (as if systemd had started it). Lost nothing if it ends before: written out then."""

    def __init__(self, fd: int):
        self.fd, self.lines, self.direct = fd, [], False
        import threading
        self.lock = threading.Lock()

    def write(self, s: str) -> int:
        with self.lock:
            if self.direct:
                os.write(self.fd, s.encode("utf-8", "replace"))
            else:
                self.lines.append(s)
        return len(s)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False

    def release(self) -> None:
        with self.lock:
            data = "".join(self.lines).encode("utf-8", "replace")
            self.lines, self.direct = [], True
        if data:
            os.write(self.fd, data)


def log_to_journal_once_adopted(held: _Held) -> None:
    """Waits until boot/adopt.sh has moved this process into scoreboard.service, then connects stdout and
    stderr to the system log the same way systemd does for its services (journalctl -u scoreboard)."""
    import socket
    import time
    until = time.monotonic() + 120
    while time.monotonic() < until:
        try:
            with open("/proc/self/cgroup") as f:
                adopted = "scoreboard.service" in f.read()
        except OSError:
            adopted = False
        if adopted and os.path.exists("/run/systemd/journal/stdout"):
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect("/run/systemd/journal/stdout")
                # identifier, unit, priority, level prefix, to syslog, to kernel log, to console
                s.sendall(b"python3\n\n6\n1\n0\n0\n0\n")
                s.shutdown(socket.SHUT_RD)
                os.dup2(s.fileno(), 1)
                os.dup2(s.fileno(), 2)
                s.close()
            except OSError:
                pass
            break
        time.sleep(0.2)
    held.release()


if os.environ.get("SCOREBOARD_EARLY") == "1":
    import atexit
    import threading
    held = _Held(2)
    sys.stdout = sys.stderr = held
    atexit.register(held.release)  # ends before it is part of the service: out to the kernel log
    threading.Thread(target=log_to_journal_once_adopted, args=(held,), daemon=True, name="journal").start()
elif sys.platform.startswith("linux") and early_scoreboard():
    _pid = early_scoreboard()
    try:
        with open(f"/proc/{_pid}/cgroup") as _a, open("/proc/self/cgroup") as _b:
            _ours = _a.read() == _b.read()
    except OSError:
        _ours = False
    if _ours:  # taken into this service by boot/adopt.sh
        keep_watch(_pid)
    try:  # not part of the service (stop and restart would miss it): replaced by a normal start
        import signal
        import time as _t
        os.kill(_pid, signal.SIGTERM)
        _t.sleep(1.0)
    except OSError:
        pass

import scoreboard  # noqa: E402

scoreboard.main()
