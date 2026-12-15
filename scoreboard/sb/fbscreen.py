"""Drawing straight to the Linux framebuffer (/dev/fb0) and reading the touchscreen from /dev/input.

Used on the BTT Pi: SDL's KMS/EGL output stays black there, while the framebuffer works. pygame then
runs with its "dummy" video driver (no window), the app draws into a normal Surface, and present()
copies it into the framebuffer. Touches become ordinary pygame mouse events, so the rest of the app
does not know the difference. No GPU and no extra libraries needed."""
import fcntl
import logging
import mmap
import os
import struct
import threading
import time
from typing import Optional, Tuple

import pygame

log = logging.getLogger("scoreboard.fb")

EV_KEY, EV_ABS, EV_SYN = 0x01, 0x03, 0x00
BTN_TOUCH, BTN_LEFT = 0x14A, 0x110
ABS_X, ABS_Y, ABS_MT_X, ABS_MT_Y, ABS_MT_TRACKING_ID = 0x00, 0x01, 0x35, 0x36, 0x39
EVENT = struct.Struct("llHHi")  # struct input_event on 64-bit Linux


def _sysfs(name: str, default: str = "") -> str:
    try:
        with open(f"/sys/class/graphics/fb0/{name}") as f:
            return f.read().strip()
    except OSError:
        return default


class FrameBuffer:
    def __init__(self, path: str = "/dev/fb0"):
        # Started by the boot itself, the system may not have /sys yet: wait for the screen's details
        until = time.monotonic() + 8
        while not os.path.exists("/sys/class/graphics/fb0/stride") and time.monotonic() < until:
            time.sleep(0.02)
        self.w, self.h = (int(v) for v in _sysfs("virtual_size", "1024,600").split(","))
        self.bpp = int(_sysfs("bits_per_pixel", "32"))
        self.stride = int(_sysfs("stride", str(self.w * self.bpp // 8)))
        self.f = self._open(path)
        self.mem = mmap.mmap(self.f.fileno(), self.stride * self.h)
        # A surface laid out exactly like the framebuffer: one copy per frame, no conversion by hand
        masks = (0xFF0000, 0x00FF00, 0x0000FF, 0)
        self.out = pygame.Surface((self.w, self.h), 0, self.bpp if self.bpp in (24, 32) else 32, masks)
        self.pitch_ok = self.out.get_pitch() == self.stride
        self._hide_console()
        self._take_over_from_splash()
        log.info("Framebuffer %dx%d, %d bpp, stride %d", self.w, self.h, self.bpp, self.stride)

    @staticmethod
    def _open(path: str):
        """Early in the boot the device's permissions may not be set yet: wait a little."""
        until = time.monotonic() + 15
        while True:
            try:
                return open(path, "r+b")
            except OSError:
                if time.monotonic() > until:
                    raise
                time.sleep(0.1)

    @staticmethod
    def _take_over_from_splash() -> None:
        """The boot picture (boot/splash.py) runs until we are ready. Both start at the same time, so:
        first say we are here (the splash checks this before it draws anything), then wait until a
        running splash is gone, so it cannot draw over our first picture."""
        running, ready = "/dev/shm/scoreboard-splash", "/dev/shm/scoreboard-ready"
        try:
            with open(ready, "w") as f:
                f.write(str(os.getpid()))
        except OSError:
            return
        until = time.monotonic() + 1.5
        while os.path.exists(running) and time.monotonic() < until:
            time.sleep(0.02)

    @staticmethod
    def _hide_console() -> None:
        """The text console shares this framebuffer: hide its blinking cursor and clear it."""
        for tty in ("/dev/tty1", "/dev/tty0"):
            try:
                with open(tty, "w") as t:
                    t.write("\033[?25l\033[2J\033[H")
                return
            except OSError:
                continue

    def raw_bytes(self, canvas: pygame.Surface) -> bytes:
        """The picture in the framebuffer's own byte layout (what /dev/fb0 holds), e.g. to show it at boot."""
        if canvas.get_size() != (self.w, self.h):
            canvas = pygame.transform.smoothscale(canvas, (self.w, self.h))
        out = self.out.copy()
        out.blit(canvas, (0, 0))
        data = out.get_buffer().raw
        row, pitch = self.w * self.bpp // 8, out.get_pitch()
        return data if pitch == row else b"".join(data[y * pitch:y * pitch + row] for y in range(self.h))

    def show(self, canvas: pygame.Surface) -> None:
        if canvas.get_size() != (self.w, self.h):
            canvas = pygame.transform.smoothscale(canvas, (self.w, self.h))
        self.out.blit(canvas, (0, 0))
        data = self.out.get_buffer().raw
        if self.pitch_ok:
            self.mem.seek(0)
            self.mem.write(data)
        else:
            row = self.w * self.bpp // 8
            pitch = self.out.get_pitch()
            for y in range(self.h):
                self.mem[y * self.stride:y * self.stride + row] = data[y * pitch:y * pitch + row]


def _absinfo(fd: int, axis: int) -> Tuple[int, int]:
    """(min, max) of an axis (EVIOCGABS)."""
    buf = bytearray(24)
    fcntl.ioctl(fd, 0x80184540 + axis, buf)
    _, lo, hi, _, _, _ = struct.unpack("6i", buf)
    return lo, hi


def _find_touch() -> Optional[str]:
    """The first input device with absolute X/Y and a touch button: the screen's touch panel."""
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return None
    for b in blocks:
        abs_bits = next((line.split("=", 1)[1] for line in b.splitlines() if line.startswith("B: ABS=")), "0")
        handlers = next((line for line in b.splitlines() if line.startswith("H: Handlers=")), "")
        ev = next((h for h in handlers.split() if h.startswith("event")), None)
        if ev and int(abs_bits.split()[-1], 16) & 0b11:
            return f"/dev/input/{ev}"
    return None


class Touch(threading.Thread):
    """Reads the touch panel and posts MOUSEBUTTONDOWN / MOUSEMOTION / MOUSEBUTTONUP in screen pixels."""

    def __init__(self, size: Tuple[int, int]):
        super().__init__(daemon=True, name="touch")
        self.size = size

    def run(self) -> None:
        while True:
            # the first seconds after power-on the panel is just appearing: look often, later now and then
            booting = time.clock_gettime(time.CLOCK_BOOTTIME) < 20
            path = _find_touch()
            if not path:
                time.sleep(0.1 if booting else 2)  # not plugged in (yet)
                continue
            try:
                self._read(path)
            except OSError as e:
                if not booting:
                    log.info("Touch %s gone (%s), looking again", path, e)
            time.sleep(0.1 if booting else 1)

    def _read(self, path: str) -> None:
        fd = os.open(path, os.O_RDONLY)
        try:
            ranges = {}
            for axis in (ABS_X, ABS_Y, ABS_MT_X, ABS_MT_Y):
                try:
                    lo, hi = _absinfo(fd, axis)
                except OSError:
                    continue
                if hi > lo:  # axes the panel does not really use report 0..0
                    ranges[axis] = (lo, hi)
            log.info("Touch panel %s, ranges %s", path, ranges)
            x = y = None
            down = was_down = False
            while True:
                data = os.read(fd, EVENT.size * 32)
                for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
                    _, _, typ, code, value = EVENT.unpack_from(data, i)
                    if typ == EV_ABS and code in ranges:
                        lo, hi = ranges[code]
                        if code in (ABS_X, ABS_MT_X):
                            x = (value - lo) * (self.size[0] - 1) // max(1, hi - lo)
                        elif code in (ABS_Y, ABS_MT_Y):
                            y = (value - lo) * (self.size[1] - 1) // max(1, hi - lo)
                    elif typ == EV_KEY and code in (BTN_TOUCH, BTN_LEFT):
                        down = value != 0
                    elif typ == EV_SYN and code == 0 and x is not None and y is not None:
                        pos = (max(0, min(self.size[0] - 1, x)), max(0, min(self.size[1] - 1, y)))
                        if down and not was_down:
                            pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1))
                        elif down:
                            pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=pos, rel=(0, 0),
                                                                 buttons=(1, 0, 0)))
                        elif was_down:
                            pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1))
                        was_down = down
        finally:
            os.close(fd)
