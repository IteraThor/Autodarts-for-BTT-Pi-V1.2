"""The program's own timers (idle, pop-ups, animations, waits): seconds that only move forward.

The board has no clock battery: after a power cut its date starts at 1970 and jumps to today once it is
online, so time.time() must only be used for times that are saved or come from files (update state,
sign-in expiry). Starts at a large number, so a time of 0 ("never") is never "just now"."""
import time

BASE = 1e9


def now() -> float:
    return BASE + time.monotonic()
