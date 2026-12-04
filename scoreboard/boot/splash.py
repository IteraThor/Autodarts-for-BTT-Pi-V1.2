#!/usr/bin/python3
"""Boot picture with a loading bar, straight on the framebuffer, until the scoreboard takes over.

Started very early by scoreboard-splash.service (as root). Python's standard library only, so it is up
within a fraction of a second. The bar fills over the time the last boot took (remembered in
/var/lib/scoreboard-splash/last) and jumps to full when the scoreboard says it is ready:

  /dev/shm/scoreboard-splash  exists while this runs (its pid)
  /dev/shm/scoreboard-ready   written by the scoreboard just before its first picture
"""
import mmap
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = os.path.join(HERE, "splash.bgr")
BAR_IMAGE, BAR_INFO = os.path.join(HERE, "splash-bar.bgr"), os.path.join(HERE, "splash-bar.txt")
STATE = "/var/lib/scoreboard-splash/last"
RUNNING, READY = "/dev/shm/scoreboard-splash", "/dev/shm/scoreboard-ready"
START_PICTURE = "/home/autodarts/scoreboard/start-screen.bgr"  # shown by init.sh instead of the logo (same check)
BAR_X, BAR_Y, BAR_W, BAR_H = 312, 500, 400, 12      # without splash-bar.*: a plain bar here
FILL = bytes((223, 85, 11))                           # blue, B G R
GIVE_UP = 120.0                                       # seconds: never block the screen longer


def load_bar():
    """The finished bar from make_splash.py: (x, y, w, h, margin, BGR bytes of the area when full), or None."""
    try:
        x, y, w, h, pad = (int(v) for v in open(BAR_INFO).read().split())
        data = open(BAR_IMAGE, "rb").read()
        return (x, y, w, h, pad, data) if len(data) == w * h * 3 and w > 2 * pad else None
    except (OSError, ValueError):
        return None


def bar_drawer(mem, stride):
    """Returns (bar length in px, draw(px)): draw shows the bar filled to px; px = length means full."""
    info = load_bar()
    if info is None:
        def plain(px: int) -> None:
            row = FILL * px
            for y in range(BAR_Y, BAR_Y + BAR_H):
                at = y * stride + BAR_X * 3
                mem[at:at + len(row)] = row
        return BAR_W, plain
    x, y, w, h, pad, data = info
    length = w - 2 * pad

    def picture(px: int) -> None:
        cols = w if px >= length else pad + px   # full: the glow past the right end too
        for r in range(h):
            at = (y + r) * stride + x * 3
            mem[at:at + cols * 3] = data[r * w * 3:r * w * 3 + cols * 3]
    return length, picture


def fb_info():
    def read(name, default):
        try:
            with open(f"/sys/class/graphics/fb0/{name}") as f:
                return f.read().strip()
        except OSError:
            return default
    w, h = (int(v) for v in read("virtual_size", "1024,600").split(","))
    return w, h, int(read("bits_per_pixel", "24")), int(read("stride", str(w * 3)))


def main() -> None:
    start = time.monotonic()
    for _ in range(100):  # the framebuffer device can take a moment to appear
        if os.path.exists("/dev/fb0"):
            break
        time.sleep(0.05)
    w, h, bpp, stride = fb_info()
    if (w, h, bpp) != (1024, 600, 24):
        return  # the picture is made for this screen only
    # Hand-over: say we are here, then check whether the scoreboard already is (then it draws, not us)
    with open(RUNNING, "w") as f:
        f.write(str(os.getpid()))
    if os.path.exists(READY):
        os.remove(RUNNING)
        return
    try:
        expected = float(open(STATE).read())
    except (OSError, ValueError):
        expected = 25.0
    expected = min(90.0, max(5.0, expected))

    # The text console draws on the same framebuffer (boot messages, clearing the screen): take it off
    # the screen for good. The scoreboard does not need it; the console still works over serial/SSH.
    for vt in range(4):
        try:
            with open(f"/sys/class/vtconsole/vtcon{vt}/name") as f:
                if "frame buffer" not in f.read():
                    continue
            with open(f"/sys/class/vtconsole/vtcon{vt}/bind", "w") as f:
                f.write("0")
        except OSError:
            pass

    try:  # the boot started the scoreboard itself (init.sh): it draws, not us
        with open("/dev/.scoreboard-early") as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"start.py" in f.read():
                os.remove(RUNNING)
                return
    except (OSError, ValueError):
        pass
    try:  # init.sh showed the scoreboard's start screen picture: leave it, no logo and no bar over it
        if not os.path.islink(START_PICTURE) and os.path.isfile(START_PICTURE) \
                and os.path.getsize(START_PICTURE) == os.path.getsize(IMAGE):
            os.remove(RUNNING)
            return
    except OSError:
        pass

    with open(IMAGE, "rb") as f:
        picture = f.read()
    fb = open("/dev/fb0", "r+b")
    mem = mmap.mmap(fb.fileno(), stride * h)
    if stride == w * 3:
        mem[0:len(picture)] = picture
    else:
        for y in range(h):
            mem[y * stride:y * stride + w * 3] = picture[y * w * 3:(y + 1) * w * 3]

    length, bar = bar_drawer(mem, stride)
    shown = 0
    try:
        while True:
            t = time.monotonic() - start
            if os.path.exists(READY):
                bar(length)
                try:  # remembered for next time's bar
                    os.makedirs(os.path.dirname(STATE), exist_ok=True)
                    with open(STATE, "w") as f:
                        f.write(f"{t:.1f}")
                except OSError:
                    pass
                break
            if t > GIVE_UP:
                break
            # smooth, never quite full until the scoreboard is really there
            share = 1 - pow(2.0, -2.2 * t / expected)
            px = int(length * min(0.97, share / 0.78))
            if px > shown:
                bar(px)
                shown = px
            time.sleep(0.05)
    finally:
        mem.close()
        fb.close()
        try:
            os.remove(RUNNING)
        except OSError:
            pass


if __name__ == "__main__":
    main()
