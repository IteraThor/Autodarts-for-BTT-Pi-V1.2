"""Keeps the SD card's safety log (the ext4 journal of the system partition) nearly empty.

When the power is pulled, Linux replays this log before it can start anything. Left alone it only
empties itself when it is full, so it holds hours of small changes: measured 2.2 s of replay at the
next start (about 800 blocks), against 0.1 s when it was emptied shortly before. Every 30 s, if
something was written since the last time, this asks the kernel to write the logged changes to their
place and empty the log (EXT4_IOC_CHECKPOINT, Linux 5.13+; takes about 30 ms). It adds next to no
writing: the changes are written to their place anyway, sooner or later.

Runs as root (the request needs it), started by scoreboard-sd-tidy.timer after the boot.
"""
import fcntl
import os
import struct
import sys
import time

EXT4_IOC_CHECKPOINT = 0x4004662B  # _IOW('f', 43, __u32)
EVERY = 30.0


def journal_info() -> str:
    """/proc/fs/jbd2/<device>-8/info of the partition the system runs from, or ''."""
    dev = ""
    with open("/proc/self/mountinfo") as f:
        for line in f:
            parts = line.split()
            if parts[4] == "/" and " - ext4 " in line:  # named by its numbers: may show as /dev/root
                dev = os.path.basename(os.path.realpath(f"/sys/dev/block/{parts[2]}"))
    path = f"/proc/fs/jbd2/{dev}-8/info"
    return path if dev and os.path.exists(path) else ""


def transactions(path: str) -> int:
    with open(path) as f:
        return int(f.readline().split()[0])


def main() -> int:
    info = journal_info()
    if not info:
        print("System partition has no ext4 safety log: nothing to do")
        return 0
    fd = os.open("/", os.O_RDONLY)
    done = -1
    while True:
        now = transactions(info)
        if now != done:
            try:
                fcntl.ioctl(fd, EXT4_IOC_CHECKPOINT, struct.pack("I", 0))
            except OSError as e:
                print(f"The kernel cannot empty the safety log ({e}): stopping")
                return 0
            done = transactions(info)  # emptying commits what was pending: count that too
        time.sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main())
