# Boot: reads what the scoreboard will need into memory while the system starts (lists made by
# make_preload.py): the scoreboard's first picture, then the network services', then the scoreboard's
# connection libraries. One small read at a time, so the system's own reads can go in between.
# Run by init.sh with "python3 -I -S" - nothing else is loaded yet.
import os
import time

DIR = "/opt/scoreboard-splash/"
CHUNK = 64 * 1024
buf = memoryview(bytearray(CHUNK))
fds = {}


def read_list(name):
    try:
        lines = open(DIR + name).read().split("\n")
    except OSError:
        return
    for line in lines:
        parts = line.split(" ", 2)
        if len(parts) != 3:
            continue
        try:
            fd = fds.get(parts[2])
            if fd is None:
                fd = fds[parts[2]] = os.open(parts[2], os.O_RDONLY)
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_RANDOM)  # exactly the listed parts, no read-ahead
            off = int(parts[0])
            end = off + int(parts[1])
            while off < end:
                n = os.preadv(fd, [buf[:min(CHUNK, end - off)]], off)
                if n <= 0:
                    break
                off += n
        except (OSError, ValueError):
            pass


done = []
# Without a screen there is no framebuffer (headless board): only the network services' files
lists = ("preload.list", "preload-net.list", "preload-later.list") if os.path.exists("/dev/fb0") else ("preload-net.list",)
for name in lists:
    read_list(name)
    done.append("%s %.2f" % (name, time.clock_gettime(time.CLOCK_BOOTTIME)))
try:  # when each list was read (boot-times.sh shows it); /run is there by now
    with open("/run/scoreboard-preload.txt", "w") as f:
        f.write("\n".join(done) + "\n")
except OSError:
    pass
