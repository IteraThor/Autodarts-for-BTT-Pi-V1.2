#!/usr/bin/env python3
"""
Autodarts scoreboard for the 7" BTT touchscreen (1024 x 600), drawn straight to the screen with pygame:
no desktop, no browser.

  python scoreboard.py            live (signs in to Autodarts on first start)
  python scoreboard.py --demo     a simulated match, no Autodarts needed
  python scoreboard.py --match <link>   follow one match (testing without the board)
  python scoreboard.py --window   a normal window on the main screen (for development)
  python scoreboard.py --snapshot out.png --after 3   save what is on screen and quit

On the Pi it opens the screen directly (SDL kmsdrm); on Windows it opens on the 1024 x 600 display.
"""
import argparse
import json
import logging
import math
import os
import re
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

def sd_notify(message: str) -> None:
    """Tells systemd (Type=notify) that the scoreboard is on the screen; services wait for it."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    import socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + addr[1:] if addr.startswith("@") else addr)
            s.sendall(message.encode())
    except OSError:
        pass


def uptime() -> float:
    """Seconds since Linux started (no /proc needed: the boot may start the scoreboard before it is there)."""
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return 0.0


T_IMPORT = uptime()  # boot timing (Pi): seconds since boot when the scoreboard began loading
HERE = os.path.dirname(os.path.abspath(__file__))
# Settings, sign-in and last game: on the board in ~/scoreboard (the program runs from the updater's
# folder, /opt/autodarts-btt/current); on a computer next to the program.
DATA = os.environ.get("SCOREBOARD_DATA") or HERE
try:
    with open(os.path.join(HERE, "..", "VERSION"), encoding="utf-8") as _f:
        VERSION = _f.read().strip() or "dev"
except OSError:
    VERSION = "dev"   # not installed as a release (development)
sys.path.insert(0, HERE)

ON_PI = sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")
if ON_PI:
    # The framebuffer (sb/fbscreen.py) on the BTT Pi: SDL's KMS output stays black there.
    # SB_DISPLAY=kms tries SDL's own KMS output instead.
    FB_MODE = os.environ.get("SB_DISPLAY", "fb") == "fb" and os.path.exists("/dev/fb0")
    os.environ["SDL_VIDEODRIVER"] = "dummy" if FB_MODE else os.environ.get("SDL_VIDEODRIVER", "kmsdrm")
else:
    FB_MODE = False
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
if ON_PI:
    # pygame loads numpy (half a second on the Pi) for surfarray, which the scoreboard never uses
    sys.modules.setdefault("numpy", None)

import pygame  # noqa: E402

from sb.demo import DemoMatch  # noqa: E402
from sb.model import MatchView, build_view  # noqa: E402
from sb.net import KEEP_FINISHED, AutodartsLink, Shared  # noqa: E402
from sb import clock as steady, lang, segments, system, wifi  # noqa: E402
T_LOADED = uptime()

W, H = 1024, 600

# Colours. Same for every look: the signal colours (checkout, bust, darts out). The thrower's row is a
# deep shade of the look with soft digits, in light mode too: bright colours and white digits streak on the BTT panel.
TAKEOUT_BG = (150, 72, 0)       # current player's card while the darts are being pulled: seen from afar
TAKEOUT_EDGE = (255, 150, 40)
ON_DARK = (240, 244, 250)       # text on coloured and deep surfaces (buttons, the thrower's row, messages)
INK = (16, 20, 30)              # text on light coloured surfaces
GREEN = (18, 207, 129)          # signal colours for text on the page: darker in light mode (set_theme)
RED = (226, 78, 103)
AMBER = (247, 212, 88)
SIGNALS = {"dark": dict(GREEN=GREEN, RED=RED, AMBER=AMBER),
           "light": dict(GREEN=(6, 140, 88), RED=(196, 38, 70), AMBER=(166, 112, 0))}
BRIGHT_GREEN, BRIGHT_RED, CHECKOUT = GREEN, RED, AMBER  # on the always-deep match surfaces
BUST_BG = (106, 22, 36)
BUST_BOX = (70, 12, 24)
BOT_BG = (52, 28, 100)
BOT_TEXT = (153, 105, 232)

# The looks: three colours, each in dark and light (Settings > Look; light or dark in Settings > Energy).
def _look(accent, grad, hero, hero_grad, edge, *, bg, glow, panel, card_edge, btn, btn_down, text_c, dim, faint,
          kb, key, key_dark, key_pop, score, outline, active, active_sub, dart_box, digits, hero_sub, on_card):
    return dict(BG=bg, BG_GLOW=glow, PANEL=panel, CARD_EDGE=card_edge, BTN=btn, BTN_DOWN=btn_down, TEXT=text_c,
                DIM=dim, FAINT=faint, SELECT=accent, PRIMARY=accent, PRIMARY_ON=(255, 255, 255), PRIMARY_GRAD=grad,
                HERO=hero, HERO_GRAD=hero_grad, KB_BG=kb, KEY=key, KEY_DARK=key_dark, KEY_POP=key_pop,
                EDGE_ACTIVE=edge, SCORE_DIM=score, OUTLINE=outline, PANEL_ACTIVE=active, ACTIVE_SUB=active_sub,
                DART_BOX=dart_box, ACTIVE_DIGITS=digits, HERO_SUB=hero_sub, ON_CARD_TEXT=on_card)


# each look's deep thrower's row, the same in dark and light
_SAPPHIRE = dict(active=(0, 18, 54), active_sub=(177, 201, 245), dart_box=(8, 32, 84), digits=(205, 214, 232),
                 hero_sub=(190, 210, 248), on_card=(16, 54, 150))
_JADE = dict(active=(0, 38, 34), active_sub=(160, 226, 208), dart_box=(2, 62, 55), digits=(204, 228, 220),
             hero_sub=(178, 236, 220), on_card=(6, 92, 80))
_AMETHYST = dict(active=(34, 8, 52), active_sub=(222, 190, 245), dart_box=(60, 18, 88), digits=(226, 214, 236),
                 hero_sub=(232, 204, 250), on_card=(104, 30, 150))

_THEMES = {
    # Sapphire: continues the boot screen - deep navy, a soft blue glow, blue gradient buttons
    ("sapphire", "dark"): _look(
        (38, 108, 238), ((58, 132, 255), (30, 92, 222)), (20, 66, 178), ((26, 84, 214), (10, 32, 96)), (70, 136, 255),
        bg=(4, 8, 19), glow=(17, 38, 88), panel=(12, 20, 38), card_edge=(27, 40, 70), btn=(24, 35, 61),
        btn_down=(46, 62, 99), text_c=(236, 241, 250), dim=(145, 159, 187), faint=(72, 86, 116), kb=(8, 14, 29),
        key=(30, 42, 70), key_dark=(19, 29, 52), key_pop=(52, 70, 110), score=(196, 205, 222), outline=(40, 56, 90),
        **_SAPPHIRE),
    ("sapphire", "light"): _look(
        (32, 98, 226), ((52, 124, 248), (28, 86, 212)), (24, 80, 200), ((40, 104, 236), (18, 56, 160)), (32, 98, 226),
        bg=(232, 238, 248), glow=(204, 220, 250), panel=(255, 255, 255), card_edge=(212, 222, 240),
        btn=(224, 232, 246), btn_down=(196, 210, 234), text_c=(14, 24, 44), dim=(80, 94, 122), faint=(148, 160, 184),
        kb=(220, 228, 242), key=(255, 255, 255), key_dark=(204, 214, 232), key_pop=(186, 202, 228),
        score=(64, 78, 104), outline=(198, 210, 232), **_SAPPHIRE),
    # Jade: deep green-black with teal - calm, and nothing like the blue
    ("jade", "dark"): _look(
        (12, 150, 132), ((30, 196, 168), (10, 128, 114)), (8, 110, 98), ((16, 152, 132), (4, 48, 44)), (44, 212, 180),
        bg=(3, 13, 12), glow=(10, 60, 52), panel=(10, 27, 25), card_edge=(22, 54, 49), btn=(17, 43, 40),
        btn_down=(34, 72, 66), text_c=(234, 247, 243), dim=(136, 176, 166), faint=(64, 100, 92), kb=(5, 19, 18),
        key=(20, 50, 46), key_dark=(12, 34, 31), key_pop=(36, 80, 72), score=(190, 214, 207), outline=(30, 70, 63),
        **_JADE),
    ("jade", "light"): _look(
        (10, 138, 122), ((26, 182, 158), (10, 124, 112)), (10, 128, 114), ((22, 168, 146), (6, 90, 82)), (10, 138, 122),
        bg=(230, 244, 240), glow=(192, 234, 222), panel=(255, 255, 255), card_edge=(202, 228, 221),
        btn=(220, 239, 234), btn_down=(190, 222, 213), text_c=(10, 36, 32), dim=(70, 106, 97), faint=(138, 170, 161),
        kb=(214, 235, 229), key=(255, 255, 255), key_dark=(196, 222, 214), key_pop=(176, 210, 200),
        score=(56, 90, 82), outline=(188, 218, 210), **_JADE),
    # Amethyst: violet night with a pink-purple glow
    ("amethyst", "dark"): _look(
        (164, 72, 218), ((200, 102, 244), (136, 50, 194)), (116, 40, 166), ((158, 60, 210), (52, 16, 86)), (206, 122, 255),
        bg=(12, 6, 19), glow=(56, 20, 78), panel=(26, 14, 37), card_edge=(55, 32, 73), btn=(43, 24, 59),
        btn_down=(72, 44, 94), text_c=(246, 238, 250), dim=(176, 154, 194), faint=(96, 76, 116), kb=(17, 9, 26),
        key=(47, 28, 65), key_dark=(31, 18, 45), key_pop=(78, 50, 104), score=(216, 200, 226), outline=(70, 44, 92),
        **_AMETHYST),
    ("amethyst", "light"): _look(
        (146, 58, 200), ((180, 90, 234), (128, 46, 184)), (128, 46, 182), ((166, 78, 224), (94, 28, 148)), (146, 58, 200),
        bg=(244, 238, 250), glow=(230, 210, 248), panel=(255, 255, 255), card_edge=(228, 214, 240),
        btn=(238, 228, 248), btn_down=(218, 200, 236), text_c=(34, 14, 48), dim=(108, 84, 128), faint=(174, 156, 190),
        kb=(232, 222, 244), key=(255, 255, 255), key_dark=(220, 206, 236), key_pop=(204, 184, 226),
        score=(84, 60, 104), outline=(218, 202, 234), **_AMETHYST),
}
THEME_NAMES = {"sapphire": "Sapphire", "jade": "Jade", "amethyst": "Amethyst"}  # the order of Settings > Look
OLD_THEMES = {"night": "sapphire", "blue": "sapphire", "graphite": "sapphire"}  # saved by older versions
DAY_HOURS = (7, 19)   # "By time": light from 7:00, dark from 19:00
THEME, MODE = "sapphire", "dark"
globals().update(_THEMES[(THEME, MODE)])  # changed with set_theme()

HEADER_H = 52
CONTROLS_SHOW = 3.0   # seconds the match controls stay up after a tap
ASSUME_FOR = 45.0     # at start-up a board that was signed in before looks ready this long while it connects
DIM_AFTER = 5         # minutes without a tap or a dart before the idle screen (Settings > Energy, 0 = never)
DIM_LEVEL = 70        # brightness of the dimmed picture, out of 255 (the backlight cannot be switched)
IDLE_CLOCK = (120, 130, 150)  # the big idle clock: easy to read across the room, not bright
IDLE_DATE = (70, 78, 94)
ROW_GAP = 6
EDGE = 6               # space around the player cards: kept small so scores stay huge

# Match setup: the choices play.autodarts.io offers for X01
DEFAULT_SETUP = {"base": 501, "in": "Straight", "out": "Double", "bulloff": "Off", "bull": "25/50",
                 "rounds": 50, "mode": "legs", "legs": 1, "sets": 1,
                 # Settings > Energy: minutes until idle, what idle shows (dim | clock | black), no idle in a match
                 "dim_after": DIM_AFTER, "idle_screen": "dim", "match_bright": True,
                 "colors": "dark"}  # Settings > Energy: dark | light | auto (by the time of day)
MAX_LEGS = 11
MAX_SETS = 11
BULLOFF_NAMES = {"Off": "No bull-off", "Normal": "Bull-off", "Official": "PDC bull-off"}
MAX_PLAYERS = 6        # Autodarts' limit per lobby
BOT_LEVELS = 11        # level n throws an average of 10 + 10 n, as on play.autodarts.io
MAX_NAME = 20
# Keyboard in the style of Gboard: letters (no number row), ?123, and a second symbol page
KB_LETTERS = ["qwertzuiopü", "asdfghjklöä", "yxcvbnm"]
KB_SYMBOLS = ["1234567890", "@#€_&-+()/", "*\"':;!?"]
KB_SYMBOLS2 = ["~`|$^°={}\\", "%[]<>£¥¢©§", "´¨•¿¡«»"]
MAX_PASSWORD = 63


def bot_average(level: int) -> int:
    return 10 + 10 * level


def player_label(p: dict, me: str) -> str:
    if p["kind"] == "me":
        return me
    if p["kind"] == "bot":
        return f"Bot {p['level']}" + ("  >>" if p.get("speed") == "fast" else "")
    return p["name"]
BUTTONS_Y = 524  # the control bar
DARTS_Y = 446    # the visit strip

log = logging.getLogger("scoreboard")


# --- drawing helpers ------------------------------------------------------------------------------
# Lettering: Inter (free, OFL - see fonts/LICENSE-Inter.txt), shipped in fonts/ so the PC and the Pi look
# the same. Sizes in this file are in the units of pygame's old built-in font; SCALE turns them into Inter
# pixel sizes of the same capital height. Without the font files the old built-in font is used.
FONT_DIR = os.path.join(HERE, "fonts")
FONT_FILES = {"medium": "Inter-Medium.otf", "semibold": "Inter-SemiBold.otf", "bold": "Inter-Bold.otf",
              "display": "InterDisplay-SemiBold.otf"}  # display: Inter drawn for big sizes (scores, clock)
SCALE = 0.70
_fonts: Dict[Tuple[int, str], pygame.font.Font] = {}
_font_paths: Dict[str, Optional[str]] = {}


def _new_font(px: int, weight: str) -> pygame.font.Font:
    """Read from the file as needed (not kept in memory); the built-in font if the file is missing."""
    if weight not in _font_paths:
        path = os.path.join(FONT_DIR, FONT_FILES.get(weight, FONT_FILES["medium"]))
        _font_paths[weight] = path if os.path.isfile(path) else None
        if _font_paths[weight] is None:
            log.warning("Font %s missing: using the built-in font", path)
    path = _font_paths[weight]
    return pygame.font.Font(path, px) if path else pygame.font.Font(None, int(px / SCALE))


def font(size: int, weight: str = "medium") -> pygame.font.Font:
    px = max(8, 2 * round(size * SCALE / 2))  # even pixel sizes only: fewer fonts open
    key = (px, weight)
    if key not in _fonts:
        _fonts[key] = _new_font(px, weight)
    return _fonts[key]


def text(surf: pygame.Surface, s: str, size: int, color, pos, anchor: str = "topleft", max_w: Optional[int] = None,
         weight: str = "medium"):
    """Draw s (translated); shrinks the font until it fits max_w. Returns its rect."""
    s = lang.tr(s)
    f = font(size, weight)
    if max_w:
        while size > 12 and f.size(s)[0] > max_w:
            size -= 4
            f = font(size, weight)
    img = f.render(s, True, color)
    rect = img.get_rect(**{anchor: pos})
    surf.blit(img, rect)
    return rect


_big_cache: Dict[tuple, pygame.Surface] = {}


def big_number(s: str, w: int, h: int, color, stretch: float = 1.12, weight: str = "display") -> pygame.Surface:
    """s as large as fits w x h, drawn a little taller than normal (a condensed look) so 3 digits stay huge.
    The digits are rendered bigger than needed and only ever scaled down, which keeps their edges sharp."""
    key = (s, w, h, color, stretch, weight)
    img = _big_cache.get(key)
    if img is None:
        size = (int(h / 0.72) // 20 + 1) * 20  # digit ink is ~0.73 of the font size; round to share fonts
        raw = _new_font(size, weight).render(s, True, color)  # not kept: saves RAM
        raw = raw.subsurface(raw.get_bounding_rect()).copy()  # just the ink, so it really fills the box
        if raw.get_height() < h:  # the estimate was small: render once more at the measured size
            size = (int(size * h / raw.get_height()) // 20 + 1) * 20
            raw = _new_font(size, weight).render(s, True, color)  # not kept: saves RAM
            raw = raw.subsurface(raw.get_bounding_rect()).copy()
        rw, rh = raw.get_size()
        th = min(h, rh)               # full height (never enlarged)
        tw = rw * th / rh / stretch   # narrower than the font draws it: the condensed look
        if tw > w:                    # too wide for the box: shrink both
            th, tw = th * w / tw, w
        img = pygame.transform.smoothscale(raw, (max(1, int(tw)), max(1, int(th))))
        if len(_big_cache) > 80:
            _big_cache.clear()
        _big_cache[key] = img
    return img


_corners: Dict[tuple, pygame.Surface] = {}


def _corner(r: int, color, width: int) -> pygame.Surface:
    """A smooth disc (or ring) of radius r, drawn 4x larger and shrunk; its quarters are the corners."""
    key = (r, color, width)
    img = _corners.get(key)
    if img is None:
        k = 4
        big = pygame.Surface((2 * r * k, 2 * r * k), pygame.SRCALPHA)
        pygame.draw.circle(big, color, (r * k, r * k), r * k)
        if width:
            pygame.draw.circle(big, (0, 0, 0, 0), (r * k, r * k), max(0, (r - width) * k))
        img = pygame.transform.smoothscale(big, (2 * r, 2 * r))
        _corners[key] = img
    return img


def round_rect(surf: pygame.Surface, color, rect, radius: int, width: int = 0) -> None:
    """A rounded rectangle (filled, or an outline of width) with smooth corners."""
    rect = pygame.Rect(rect)
    color = tuple(color)[:3]
    r = min(radius, rect.w // 2, rect.h // 2)
    if r < 3:
        pygame.draw.rect(surf, color, rect, width, border_radius=r)
        return
    disc = _corner(r, color, width)
    for pos, part in (((rect.x, rect.y), (0, 0)), ((rect.right - r, rect.y), (r, 0)),
                      ((rect.x, rect.bottom - r), (0, r)), ((rect.right - r, rect.bottom - r), (r, r))):
        surf.blit(disc, pos, (part[0], part[1], r, r))
    if width == 0:
        pygame.draw.rect(surf, color, (rect.x + r, rect.y, rect.w - 2 * r, rect.h))
        pygame.draw.rect(surf, color, (rect.x, rect.y + r, r, rect.h - 2 * r))
        pygame.draw.rect(surf, color, (rect.right - r, rect.y + r, r, rect.h - 2 * r))
    else:
        pygame.draw.rect(surf, color, (rect.x + r, rect.y, rect.w - 2 * r, width))
        pygame.draw.rect(surf, color, (rect.x + r, rect.bottom - width, rect.w - 2 * r, width))
        pygame.draw.rect(surf, color, (rect.x, rect.y + r, width, rect.h - 2 * r))
        pygame.draw.rect(surf, color, (rect.right - width, rect.y + r, width, rect.h - 2 * r))


_grads: Dict[tuple, pygame.Surface] = {}


def _mix(a, b, t: float) -> tuple:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def gradient(size, top, bottom, radius: int = 0, keep: bool = True) -> pygame.Surface:
    """A top-to-bottom colour blend, optionally with rounded corners; kept (buttons are drawn every frame)."""
    w, h = int(size[0]), int(size[1])
    key = (w, h, tuple(top), tuple(bottom), radius)
    img = _grads.get(key)
    if img is None:
        img = pygame.Surface((w, h), pygame.SRCALPHA)
        for y in range(h):
            pygame.draw.line(img, _mix(top, bottom, y / max(1, h - 1)), (0, y), (w - 1, y))
        if radius:
            mask = pygame.Surface((w, h), pygame.SRCALPHA)
            round_rect(mask, (255, 255, 255), (0, 0, w, h), radius)
            img.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        if keep:
            if len(_grads) > 60:
                _grads.clear()
            _grads[key] = img
    return img


_bg: Optional[pygame.Surface] = None


def paint_background(surf: pygame.Surface) -> None:
    """The screen's background: one colour, or (Night) a soft glow from the top left, made once."""
    global _bg
    if BG_GLOW is None:
        surf.fill(BG)
        return
    if _bg is None:
        sw, sh = 48, 28
        small = pygame.Surface((sw, sh))
        for y in range(sh):
            for x in range(sw):
                d = math.hypot((x / (sw - 1) - 0.12) * 1.3, y / (sh - 1) - 0.05)
                small.set_at((x, y), _mix(BG, BG_GLOW, max(0.0, 1 - d) ** 2.2))
        _bg = pygame.transform.smoothscale(small, (W, H))
        # a faint grain over the blend, so the panel shows no bands
        import random
        rnd = random.Random(7)
        grain = pygame.Surface((64, 64))
        for y in range(64):
            for x in range(64):
                v = rnd.randint(0, 2)
                grain.set_at((x, y), (v, v, v))
        for y in range(0, H, 64):
            for x in range(0, W, 64):
                _bg.blit(grain, (x, y), special_flags=pygame.BLEND_ADD)
    surf.blit(_bg, (0, 0))


def hero_surface(w: int, h: int, radius: int = 22) -> pygame.Surface:
    """The New match card: a blue blend with the faint rings of a dartboard in its corner; made once."""
    key = ("hero", w, h, radius)
    img = _grads.get(key)
    if img is None:
        img = gradient((w, h), *HERO_GRAD, keep=False) if HERO_GRAD else None
        if img is None:
            img = pygame.Surface((w, h), pygame.SRCALPHA)
            img.fill(HERO)
        # smooth (anti-aliased) rings and lines blended straight onto the card: no big helper picture
        from pygame import gfxdraw
        flat = pygame.Surface((w, h))
        flat.blit(img, (0, 0))
        cx, cy = w + 30, h - 70
        for r, a in ((100, 34), (170, 26), (250, 30), (330, 22), (420, 26), (500, 16)):
            for rr in (r, r - 1):  # two pixels wide
                gfxdraw.aacircle(flat, cx, cy, rr, (255, 255, 255, a))
        for i in range(20):
            ang = math.radians(9 + 18 * i)
            p1 = (round(cx + 100 * math.cos(ang)), round(cy - 100 * math.sin(ang)))
            p2 = (round(cx + 500 * math.cos(ang)), round(cy - 500 * math.sin(ang)))
            gfxdraw.line(flat, *p1, *p2, (255, 255, 255, 14))  # so faint that steps do not show
        img = pygame.Surface((w, h), pygame.SRCALPHA)
        img.blit(flat, (0, 0))
        mask = pygame.Surface((w, h), pygame.SRCALPHA)
        round_rect(mask, (255, 255, 255), (0, 0, w, h), radius)
        img.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        _grads[key] = img
    return img


def draw_card(surf: pygame.Surface, rect, radius: int = 20, color=None) -> None:
    """A surface on the background: filled, with a hairline edge in the Night look."""
    round_rect(surf, color or PANEL, rect, radius)
    if CARD_EDGE is not None:
        round_rect(surf, CARD_EDGE, rect, radius, width=1)


def status_pill(surf: pygame.Surface, status: str, pos) -> pygame.Rect:
    """A small rounded label: Online / Connecting / Offline, with a coloured dot."""
    label, color = {"online": ("Online", GREEN), "offline": ("Offline", RED)}.get(status, ("Connecting", AMBER))
    f = font(28)
    r = pygame.Rect(pos[0], 0, f.size(label)[0] + 50, 38)
    r.centery = pos[1]
    round_rect(surf, PANEL, r, 19)
    pygame.draw.circle(surf, color, (r.x + 20, r.centery), 7)
    text(surf, label, 28, TEXT, (r.x + 34, r.centery + 1), "midleft")
    return r


def network_icon(surf: pygame.Surface, center, reading=None, bg=None) -> None:
    """Wi-Fi arcs filled by signal strength, a cable symbol, or a crossed-out Wi-Fi when there is no network."""
    kind, level = reading or wifi.state
    bg = PANEL if bg is None else bg
    x, y = center
    if kind == "unknown":
        return
    if kind == "wired":
        round_rect(surf, DIM, (x - 13, y - 12, 26, 18), 3)
        pygame.draw.rect(surf, bg, (x - 7, y - 6, 14, 8))
        pygame.draw.rect(surf, DIM, (x - 3, y + 6, 6, 8))
        return
    bars = 0 if kind == "none" else 3 if level >= 70 else 2 if level >= 40 else 1
    base = (x, y + 12)
    pygame.draw.circle(surf, TEXT if bars else FAINT, base, 4)
    for i, r in enumerate((13, 22, 31)):
        rect = pygame.Rect(0, 0, 2 * r, 2 * r)
        rect.center = base
        pygame.draw.arc(surf, TEXT if i < bars else FAINT, rect, math.radians(50), math.radians(130), 4)
    if kind == "none":
        pygame.draw.line(surf, RED, (x - 16, y - 16), (x + 16, y + 14), 4)


def no_signal_icon(surf: pygame.Surface, center) -> None:
    """Red Wi-Fi with a line through it: no internet."""
    x, y = center
    base = (x, y + 12)
    pygame.draw.circle(surf, RED, base, 4)
    for r in (13, 22, 31):
        rect = pygame.Rect(0, 0, 2 * r, 2 * r)
        rect.center = base
        pygame.draw.arc(surf, RED, rect, math.radians(50), math.radians(130), 4)
    pygame.draw.line(surf, RED, (x - 18, y - 16), (x + 18, y + 16), 5)


_gears: Dict[tuple, pygame.Surface] = {}


def gear_icon(surf: pygame.Surface, center, r: int, color, hole=None) -> None:
    """A cog: 8 teeth around a ring. Drawn 4x larger and shrunk smoothly, so its edges are clean; kept."""
    hole = PANEL if hole is None else hole
    key = (r, tuple(color), tuple(hole))
    img = _gears.get(key)
    if img is None:
        k = 4
        R = r * k
        big = pygame.Surface((2 * R + 8, 2 * R + 8), pygame.SRCALPHA)
        x = y = R + 4
        for t in range(8):
            a = math.radians(t * 45)
            ca, sa = math.cos(a), math.sin(a)
            pts = [(x + R * (dr * ca - dt * sa), y + R * (dr * sa + dt * ca))
                   for dr, dt in ((0.55, -0.22), (1.0, -0.17), (1.0, 0.17), (0.55, 0.22))]
            pygame.draw.polygon(big, color, pts)
        pygame.draw.circle(big, color, (x, y), int(R * 0.75))
        pygame.draw.circle(big, (0, 0, 0, 0), (x, y), int(R * 0.32))  # a real hole: the button shows through
        img = pygame.transform.smoothscale(big, (big.get_width() // k, big.get_height() // k))
        _gears[key] = img
    surf.blit(img, img.get_rect(center=center))


_icons: Dict[tuple, pygame.Surface] = {}


def key_icon(surf: pygame.Surface, kind: str, center, color, filled: bool = False) -> None:
    """Shift arrow, backspace and tick for the keyboard; smooth and kept."""
    key = (kind, tuple(color), filled)
    img = _icons.get(key)
    if img is None:
        k, n = 4, 40
        big = pygame.Surface((n * k, n * k), pygame.SRCALPHA)
        P = lambda pts: [(x * k, y * k) for x, y in pts]  # noqa: E731
        if kind == "shift":
            pts = P([(20, 5), (35, 21), (27, 21), (27, 33), (13, 33), (13, 21), (5, 21)])
            pygame.draw.polygon(big, color, pts, 0 if filled else 3 * k)
        elif kind == "back":
            pygame.draw.polygon(big, color, P([(2, 20), (13, 8), (37, 8), (37, 32), (13, 32)]), 3 * k)
            pygame.draw.line(big, color, (18 * k, 14 * k), (29 * k, 26 * k), 3 * k)
            pygame.draw.line(big, color, (29 * k, 14 * k), (18 * k, 26 * k), 3 * k)
        elif kind == "ok":
            pygame.draw.lines(big, color, False, P([(8, 21), (16, 29), (32, 11)]), 4 * k)
        elif kind == "chev":  # back
            pygame.draw.lines(big, color, False, P([(25, 8), (13, 20), (25, 32)]), 4 * k)
            for x, y in ((25, 8), (13, 20), (25, 32)):  # round ends and joint
                pygame.draw.circle(big, color, (x * k, y * k), 2 * k)
        img = pygame.transform.smoothscale(big, (n, n))
        _icons[key] = img
    surf.blit(img, img.get_rect(center=center))


def lock_icon(surf: pygame.Surface, center, color=None) -> None:
    color = DIM if color is None else color
    x, y = center
    round_rect(surf, color, (x - 9, y - 2, 18, 14), 3)
    pygame.draw.arc(surf, color, (x - 7, y - 13, 14, 20), 0, math.pi, 3)


def _luminance(c) -> float:
    def ch(v: int) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def readable(bg) -> tuple:
    """TEXT, or the light or dark ink, whichever contrasts most with bg."""
    lb = _luminance(bg)
    def contrast(fg) -> float:
        lf = _luminance(fg)
        return (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)
    if contrast(ON_DARK) >= 3.0:  # white text on every coloured surface where it reads well
        return ON_DARK
    return max((TEXT, ON_DARK, INK), key=contrast)


def spinner(surf: pygame.Surface, center, r: int, now: float) -> None:
    """A ring of dots, one bright, going round: something is on its way."""
    n = 10
    lead = int(now * 12) % n
    for i in range(n):
        a = 2 * math.pi * i / n - math.pi / 2
        fade = ((i - lead) % n) / n  # 0 = the lead dot
        col = _mix(SELECT, BG, min(0.85, fade))
        pygame.draw.circle(surf, col, (int(center[0] + r * math.cos(a)), int(center[1] + r * math.sin(a))),
                           max(3, r // 6))


class Button:
    def __init__(self, rect: Tuple[int, int, int, int], label: str, action: Callable[[], None],
                 color=None, text_color=None, size: int = 40):
        self.rect = pygame.Rect(rect)
        self.label, self.action, self.size = label, action, size
        self.color = BTN if color is None else color            # the look can change while running
        self.text_color = TEXT if text_color is None else text_color

    def draw(self, surf: pygame.Surface, pressed: bool) -> None:
        if self.color == PRIMARY and PRIMARY_GRAD and not pressed:
            surf.blit(gradient(self.rect.size, *PRIMARY_GRAD, radius=14), self.rect)
        else:
            round_rect(surf, BTN_DOWN if pressed else self.color, self.rect, 14)
        if self.label:
            fg = self.text_color
            if fg == TEXT:  # the main text colour: light or dark, whichever reads better on this button
                fg = readable(BTN_DOWN if pressed else self.color)
            text(surf, self.label, self.size, fg, self.rect.center, "center", self.rect.w - 20,
                 weight="semibold")


# --- the number wheel for corrections ---------------------------------------------------------------
# The numbers go round in the order they sit on the board (20, 1, 18, ...): what the camera mixed up is
# usually a neighbour, one flick away. The wheel picks the number, a button beside it the field.
WHEEL = pygame.Rect(16, 16, 300, H - 32)
WHEEL_ROW = 92                    # height of one number on the wheel


def field_name(label: str) -> str:
    """T20, S5, D16, 25, Bull or Miss, however the dart was written; "" for no dart."""
    try:
        num, mult = segments.parse(label)
    except (ValueError, KeyError, IndexError):
        return ""
    if num == 0:
        return "Miss" if label.strip() else ""
    if num == 25:
        return "Bull" if mult == 2 else "25"
    return f"{'SDT'[mult - 1]}{num}"


def set_theme(name: str, mode: str = "") -> None:
    """Switch the look (and light or dark): its colours, and drop the pictures made in the old one (no extra memory)."""
    global THEME, MODE, _bg
    name = OLD_THEMES.get(name, name)
    THEME = name if name in THEME_NAMES else "sapphire"
    MODE = mode if mode in ("dark", "light") else MODE
    globals().update(_THEMES[(THEME, MODE)])
    globals().update(SIGNALS[MODE])
    _bg = None
    for cache in (_grads, _big_cache, _corners, _gears, _icons):
        cache.clear()


# --- the app --------------------------------------------------------------------------------------
class App:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.cfg = self._load_config()
        self.shared = Shared()
        self.demo: Optional[DemoMatch] = DemoMatch() if args.demo else None
        self.link: Optional[AutodartsLink] = None
        if not args.demo:
            self.link = self._new_link()  # started after the first picture: the screen comes first
        # Feels instant: a board that was signed in before shows the account and a ready start screen at once,
        # from what it remembers; Start match waits for the connection if it is quicker than the Wi-Fi.
        self.assume_until = 0.0
        self.picture_only = False  # drawing the boot picture of the start screen (see _save_start_picture)
        self.pending_start: Optional[dict] = None
        self.identity_saved: tuple = ()
        if self.link and self.link.sec.get("refresh_token"):
            ident = self._load_identity()
            if ident.get("user"):
                with self.shared.lock:
                    for k in ("user", "user_id", "board_id", "board_name", "boards"):
                        setattr(self.shared, k, ident.get(k) or getattr(self.shared, k))
                    try:
                        with open(self.AVATAR_FILE, "rb") as f:
                            self.shared.avatar = f.read()
                    except OSError:
                        pass
                    self.shared.bump()
                self.identity_saved = self._identity_key()
                self.assume_until = steady.now() + ASSUME_FOR
        self.background_started = False
        self.started_at = steady.now()
        self.menu_open = False
        self.buttons: List[Button] = []
        self.pressed: Optional[Button] = None
        self.dirty = True
        self.seen = (-1, -1)
        self.last_second = -1
        self.active_at = steady.now()  # last tap or game event: the picture dims a while after it
        self.dimmed = False
        self.activity_seen: tuple = ()
        self.toast_until = 0.0
        self.qr_cache: Dict[str, pygame.Surface] = {}
        self.match_running = False
        self.in_match_view = False
        self.controls_until = 0.0
        self.player_edit: Optional[int] = None   # the player whose options are open
        self.fix: Optional[dict] = None          # dart correction: {"index": 0-2, "was": label}
        self.finger: Tuple[int, int] = (0, 0)    # where the last touch is/was
        self.takeout = False                     # the board waits for the darts to be pulled
        self.login_user = ""                     # username typed for the password sign-in (no password kept)
        self.login_hidden = False                # Back on the sign-in screen: show the start screen instead
        self.fb = None                           # the framebuffer, on the Pi
        self.power_msg = ""                      # "Restarting ..." while the Pi goes down
        self.kb = {"text": "", "index": None, "shift": True}
        self.view = "main"          # main | setup | boards
        self.confirm_end = False    # "End match" was tapped once
        self.setup = self._load_setup()
        lang.set_language(self.setup.get("lang", "en"))
        set_theme(self.setup.get("theme", "sapphire"), self.wanted_mode())
        self.confirm = ""           # a setting tapped once that needs a second tap ("signout", "disconnect")
        self.sw_asked, self.sw_asked_what = 0.0, ""   # a Check/Update button was just tapped (and which)
        self.back_after_update()
        self.sys_seen = -1
        self.avatar_cache: Dict[tuple, pygame.Surface] = {}
        self.net_seen = wifi.state

    def back_after_update(self) -> None:
        """The scoreboard was restarted by an update started on this screen: show how it went."""
        st = system.update_state()
        # only once (the mark is removed), and only with a sane clock: after a power cut the date starts at
        # 1970 and every saved time would look like "just now"
        at = self.setup.pop("sw_update_at", None)
        if at is None:
            return
        self._save_setup()
        age = time.time() - at
        done_ago = time.time() - st.get("finished", 0)
        if 0 <= age < 1800 and (st.get("phase") == "restarting" or 0 <= done_ago < 180):
            self.view = "software"

    def start_background(self) -> None:
        """The Autodarts connection and the Wi-Fi watcher: once the first picture is on the screen."""
        self.background_started = True
        if ON_PI:  # boot timing
            logging.getLogger("scoreboard").info(
                "First picture %.1f s after boot (loading %.1f-%.1f s, display ready %.1f s)",
                uptime(), T_IMPORT, T_LOADED, self.t_display)
        sd_notify("READY=1")
        if self.link:
            self.link.start()
        wifi.start()

    SETUP_FILE = os.path.join(DATA, "last_game.json")
    IDENTITY_FILE = os.path.join(DATA, "identity.json")  # account name and board from the last connection
    AVATAR_FILE = os.path.join(DATA, "avatar.img")
    # The start screen as a picture in the screen's own format (clock left empty): shown by the boot
    # (boot/init.sh) the moment Linux starts, until this program takes over a few seconds later.
    START_PICTURE = os.path.join(DATA, "start-screen.bgr")

    def _save_start_picture(self, status: str, status_text: str, board_name: str, board_status: str,
                            user: str) -> None:
        """Keep START_PICTURE like the start screen: only redrawn when something on it changed."""
        if not ON_PI or self.fb is None or self.pressed is not None or self.menu_open:
            return
        sh = self.shared
        key = (THEME, MODE, lang.current, user, board_name, hash(sh.avatar) if sh.avatar else None,
               json.dumps(self.setup, sort_keys=True, default=str), self.cfg.get("rotate"))
        if key == getattr(self, "start_picture_key", None):
            return
        self.start_picture_key = key
        canvas, buttons = self.canvas, self.buttons
        try:
            self.canvas, self.buttons, self.picture_only = pygame.Surface((W, H)), [], True
            paint_background(self.canvas)
            self.draw_idle(status, status_text, board_name, board_status, user)
            img = pygame.transform.rotate(self.canvas, 180) if self.cfg.get("rotate") == 180 else self.canvas
            data = self.fb.raw_bytes(img)
        finally:
            self.canvas, self.buttons, self.picture_only = canvas, buttons, False
        try:
            with open(self.START_PICTURE, "rb") as f:
                if f.read() == data:
                    return
        except OSError:
            pass
        try:
            tmp = self.START_PICTURE + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.START_PICTURE)
            logging.getLogger("scoreboard").info("Start screen picture saved for the next boot")
        except OSError as e:
            logging.getLogger("scoreboard").info("Start screen picture not saved: %s", e)

    def _load_identity(self) -> dict:
        try:
            with open(self.IDENTITY_FILE, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _identity_key(self) -> tuple:
        sh = self.shared
        return (sh.user, sh.user_id, sh.board_id, sh.board_name, tuple(b.get("id") for b in sh.boards),
                hash(sh.avatar) if sh.avatar else None)  # same picture again: nothing is written

    def _save_identity(self) -> None:
        """Remember who is signed in, for an instant start screen next time (only when it changed)."""
        key = self._identity_key()
        if key == self.identity_saved or not self.shared.user:
            return
        self.identity_saved = key
        sh = self.shared
        try:
            with open(self.IDENTITY_FILE, "w", encoding="utf-8") as f:
                json.dump({"user": sh.user, "user_id": sh.user_id, "board_id": sh.board_id,
                           "board_name": sh.board_name, "boards": sh.boards}, f)
            if sh.avatar:
                with open(self.AVATAR_FILE, "wb") as f:
                    f.write(sh.avatar)
        except OSError:
            pass

    def _forget_identity(self) -> None:
        self.assume_until, self.pending_start, self.identity_saved = 0.0, None, ()
        for path in (self.IDENTITY_FILE, self.AVATAR_FILE, self.START_PICTURE):
            try:
                os.remove(path)
            except OSError:
                pass

    def _load_setup(self) -> dict:
        setup = dict(DEFAULT_SETUP, players=[{"kind": "me"}, {"kind": "guest", "name": "Guest"}], recent=[])
        try:
            with open(self.SETUP_FILE, encoding="utf-8") as f:
                setup.update(json.load(f))
        except (OSError, ValueError):
            pass
        if "guests" in setup:  # older format
            setup["players"] = [{"kind": "me"}] + [{"kind": "guest", "name": g} for g in setup.pop("guests")]
        if setup.get("mode") in ("dark", "light", "auto"):  # 1.0.1 test builds kept it with legs / sets
            setup["colors"], setup["mode"] = setup["mode"], "legs"
        return setup

    def _save_setup(self) -> None:
        try:
            with open(self.SETUP_FILE, "w", encoding="utf-8") as f:
                json.dump(self.setup, f)
        except OSError:
            pass

    def _new_link(self) -> AutodartsLink:
        match = self.args.match
        if match:
            ids = re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", match.lower())
            match = ids[-1] if ids else match
        return AutodartsLink(self.shared, os.path.join(DATA, "secrets.json"),
                             self.cfg.get("board_manager", "http://127.0.0.1:3180"),
                             follow_match=match, raw_log=os.path.join(DATA, "live-log.txt") if self.args.log else None)

    @staticmethod
    def _load_config() -> dict:
        try:
            with open(os.path.join(DATA, "config.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    # --- display ----------------------------------------------------------------------------------
    def open_display(self) -> None:
        self.t_display = 0.0
        pygame.display.init()
        pygame.font.init()
        if self.args.window:
            self.screen = pygame.display.set_mode((W, H))
        elif FB_MODE:
            from sb.fbscreen import FrameBuffer, Touch
            self.screen = pygame.display.set_mode((W, H))
            self.fb = FrameBuffer()
            Touch((W, H)).start()
        elif ON_PI:
            self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
        else:
            sizes = pygame.display.get_desktop_sizes()
            idx = self.cfg.get("display")
            if idx is None:
                idx = next((i for i, s in enumerate(sizes) if tuple(s) == (W, H)), 0)
            self.screen = pygame.display.set_mode((W, H), pygame.NOFRAME, display=idx)
        pygame.display.set_caption("Autodarts Scoreboard")
        self.canvas = pygame.Surface((W, H)) if self.screen.get_size() != (W, H) or self.cfg.get("rotate") else self.screen
        log.info("Screen %s, canvas %s", self.screen.get_size(), self.canvas.get_size())
        self.t_display = uptime()

    def to_canvas(self, pos: Tuple[int, int]) -> Tuple[int, int]:
        sw, sh = self.screen.get_size()
        x, y = pos[0] * W // sw, pos[1] * H // sh
        if self.cfg.get("rotate") == 180:
            x, y = W - 1 - x, H - 1 - y
        return x, y

    def wake(self) -> None:
        if self.dimmed:
            self.dimmed = False
            self.dirty = True

    def present(self) -> None:
        if self.dimmed:  # the screen's backlight itself cannot be dimmed from the board: darker pictures
            self.present_image(self.idle_picture())
        else:
            self.present_image(self.canvas)

    def idle_picture(self) -> pygame.Surface:
        """What the screen shows when nobody uses it (Settings > Energy)."""
        mode = self.setup.get("idle_screen", "dim")
        if mode == "dim":
            img = self.canvas.copy()
            img.fill((DIM_LEVEL, DIM_LEVEL, DIM_LEVEL), special_flags=pygame.BLEND_MULT)
            return img
        img = pygame.Surface((W, H))
        img.fill((0, 0, 0))
        if mode == "clock":
            digits = big_number(time.strftime("%H:%M"), W - 200, 280, IDLE_CLOCK, stretch=1.0, weight="display")
            img.blit(digits, digits.get_rect(center=(W // 2, H // 2 - 36)))
            text(img, time.strftime("%A, %d %B"), 44, IDLE_DATE, (W // 2, H // 2 + 150), "center", W - 100)
        return img

    def present_image(self, canvas: pygame.Surface) -> None:
        if self.fb is not None:
            img = pygame.transform.rotate(canvas, 180) if self.cfg.get("rotate") == 180 else canvas
            self.fb.show(img)
            return
        if canvas is not self.screen:
            img = canvas
            if self.cfg.get("rotate") == 180:
                img = pygame.transform.rotate(img, 180)
            if img.get_size() != self.screen.get_size():
                img = pygame.transform.smoothscale(img, self.screen.get_size())
            self.screen.blit(img, (0, 0))
        pygame.display.flip()

    # --- actions ----------------------------------------------------------------------------------
    def undo(self) -> None:
        if self.demo:
            self.demo.undo()
            self.toast("Undo")
        elif self.link:
            self.link.undo()

    def next_player(self) -> None:
        if self.demo:
            self.demo.next_player()
            self.toast("Next player")
        elif self.link:
            self.link.next_player()

    def reset_board(self) -> None:
        if self.demo:
            self.demo.reset_board()
            self.toast("Board reset")
        elif self.link:
            self.link.reset_board()

    def calibrate_board(self) -> None:
        if self.demo:
            self.toast("Calibrating board ...")
        elif self.link:
            self.link.calibrate_board()

    def is_pressed(self, b: "Button") -> bool:
        """Is the finger on b? (Buttons are made anew every frame, so compare where they are.)"""
        return self.pressed is not None and self.pressed.rect == b.rect and self.pressed.label == b.label

    def toast(self, s: str, ok: bool = True) -> None:
        self.shared.say(s, ok)

    # Match setup
    def open_setup(self) -> None:
        self.view = "setup"

    def close_view(self) -> None:
        self.view = "main"
        self.menu_open = False

    def set_option(self, key: str, value) -> Callable[[], None]:
        def act() -> None:
            self.setup[key] = value
        return act

    # Players
    def player_names(self) -> List[str]:
        me = self.shared.user or "You"
        return [player_label(p, me) for p in self.setup["players"]]

    def edit_player(self, i: int) -> Callable[[], None]:
        def act() -> None:
            self.player_edit = i
        return act

    def add_me(self) -> None:
        if len(self.setup["players"]) < MAX_PLAYERS:
            self.setup["players"].insert(0, {"kind": "me"})

    def add_bot(self) -> None:
        players = self.setup["players"]
        if len(players) < MAX_PLAYERS:
            players.append({"kind": "bot", "level": self.setup.get("bot_level", 5),
                            "speed": self.setup.get("bot_speed", "realistic")})
            self.player_edit = len(players) - 1  # straight to its level

    def open_account_login(self) -> None:
        """Sign in by typing: username or email first, then the password."""
        self.kb = {"text": self.login_user, "index": None, "shift": False, "purpose": "user", "sym": 0}
        self.view = "keyboard"

    def open_password_login(self) -> None:
        if not self.login_user:  # the username comes first
            self.open_account_login()
            return
        self.kb = {"text": "", "index": None, "shift": False, "purpose": "pass", "sym": 0}
        self.view = "keyboard"

    def open_keyboard(self, index: Optional[int] = None) -> None:
        """Type a new player's name (index None) or rename one."""
        name = self.setup["players"][index].get("name", "") if index is not None else ""
        self.kb = {"text": name, "index": index, "shift": not name, "purpose": "name", "sym": False}
        self.player_edit = None
        self.view = "keyboard"

    def player_action(self, what: str) -> Callable[[], None]:
        def act() -> None:
            i, players = self.player_edit, self.setup["players"]
            if i is None or i >= len(players):
                return
            p = players[i]
            if what == "remove":
                if p["kind"] == "guest" and p.get("name"):
                    recent = [r for r in self.setup.get("recent", []) if r.lower() != p["name"].lower()]
                    self.setup["recent"] = [p["name"]] + recent[:9]
                del players[i]
                self.player_edit = None
            elif what == "first":
                players.insert(0, players.pop(i))
                self.player_edit = None
            elif what == "rename":
                self.open_keyboard(i)
            elif what in ("level-", "level+"):
                p["level"] = max(1, min(BOT_LEVELS, p["level"] + (1 if what == "level+" else -1)))
                self.setup["bot_level"] = p["level"]
            elif what == "speed":
                p["speed"] = "fast" if p.get("speed") != "fast" else "realistic"
                self.setup["bot_speed"] = p["speed"]
            elif what == "close":
                self.player_edit = None
        return act

    # On-screen keyboard
    def key(self, ch: str) -> Callable[[], None]:
        def act() -> None:
            kb = self.kb
            if kb.get("purpose") in ("wifi", "user", "pass"):
                if len(kb["text"]) < MAX_PASSWORD + 60:
                    kb["text"] += ch if kb["shift"] else ch.lower()
                kb["shift"] = False  # passwords: no automatic capitals; shift is for one letter, as on a phone
                return
            if len(kb["text"]) < MAX_NAME:
                kb["text"] += ch if kb["shift"] else ch.lower()
            kb["shift"] = ch in " -"  # capital after a space or hyphen
        return act

    def key_special(self, what: str) -> Callable[[], None]:
        def act() -> None:
            kb = self.kb
            wifi_pw = kb.get("purpose") == "wifi"
            account = kb.get("purpose") in ("user", "pass")
            if what == "del":
                kb["text"] = kb["text"][:-1]
                if not wifi_pw and not account:
                    kb["shift"] = not kb["text"] or kb["text"][-1] in " -"
            elif what == "shift":
                kb["shift"] = not kb["shift"]
            elif what == "sym":
                kb["sym"] = 0 if kb.get("sym") else 1
            elif what == "page":
                kb["sym"] = 2 if kb.get("sym") == 1 else 1
            elif what == "cancel":
                kb["text"] = ""
                self.view = "wifi" if wifi_pw else "main" if account else "setup"
            elif what == "ok" and kb.get("purpose") == "user":
                if kb["text"].strip():
                    self.login_user = kb["text"].strip()
                    self.kb = {"text": "", "index": None, "shift": False, "purpose": "pass", "sym": 0}
            elif what == "ok" and kb.get("purpose") == "pass":
                if kb["text"] and self.link:
                    pw, kb["text"] = kb["text"], ""
                    self.view = "main"
                    self.link.password_login(self.login_user, pw)
            elif what == "ok" and wifi_pw:
                if len(kb["text"]) >= 8:  # WPA passwords have 8-63 characters
                    ssid, pw = kb["ssid"], kb["text"]
                    kb["text"] = ""
                    self.view = "wifi"
                    system.run(lambda: system.connect(ssid, pw), "connect")
                else:
                    self.toast("A Wi-Fi password has at least 8 characters", ok=False)
            elif what == "ok":
                self.use_name(kb["text"])()
        return act

    def use_name(self, name: str) -> Callable[[], None]:
        def act() -> None:
            name_ = " ".join(name.split())
            if not name_:
                return
            players, kb = self.setup["players"], self.kb
            taken = [n.lower() for i, n in enumerate(self.player_names()) if i != kb["index"]]
            if name_.lower() in taken:
                self.toast("That name is already playing", ok=False)
                return
            if kb["index"] is None:
                if len(players) >= MAX_PLAYERS:
                    return
                players.append({"kind": "guest", "name": name_})
            else:
                players[kb["index"]]["name"] = name_
            recent = [r for r in self.setup.get("recent", []) if r.lower() != name_.lower()]
            self.setup["recent"] = [name_] + recent[:9]
            self._save_setup()
            self.view = "setup"
        return act

    def add_recent(self, name: str) -> Callable[[], None]:
        def act() -> None:
            self.kb = {"text": "", "index": None, "shift": True, "purpose": "name", "sym": False}
            self.use_name(name)()
        return act

    def step(self, key: str, delta: int, top: int) -> Callable[[], None]:
        def act() -> None:
            self.setup[key] = max(1, min(top, self.setup[key] + delta))
        return act

    def open_rules(self) -> None:
        self.rules_from = self.view if self.view in ("main", "setup") else "main"
        self.view = "rules"

    def close_rules(self) -> None:
        self._save_setup()  # kept even if no match is started now
        self.view = getattr(self, "rules_from", "main")

    def match_summary(self) -> str:
        st = self.setup
        first = (f"First to {st['sets']} set{'s' if st['sets'] > 1 else ''}" if st["mode"] == "sets"
                 else f"First to {st['legs']} leg{'s' if st['legs'] > 1 else ''}")
        return f"X01  ·  {st['base']}  ·  {st['out']} out  ·  {first}"

    def rules_summary(self) -> str:
        st = self.setup
        return "  ·  ".join([f"{st['in']} in", f"{st['out']} out", BULLOFF_NAMES.get(st["bulloff"], st["bulloff"]),
                             f"Bull {st['bull']}", f"{st['rounds']} rounds"])

    def start_match(self) -> None:
        st = self.setup
        if not any(p["kind"] != "bot" for p in st["players"]):
            self.toast("Add at least one person", ok=False)
            return
        self._save_setup()
        self.view = "main"
        if self.demo:
            self.demo = DemoMatch(self.player_names(), base=st["base"], legs_to_win=st["legs"])
            self.toast("Game on!")
        elif self.link:
            if self.shared.status == "online":
                self.link.start_match(st)
            else:  # still connecting at start-up: starts by itself the moment the connection is there
                self.pending_start = dict(st)

    def end_match(self) -> None:
        if not self.confirm_end:
            self.confirm_end = True  # a second tap ends it
            return
        self.confirm_end = False
        self.menu_open = False
        if self.demo:
            self.demo = DemoMatch()
            self.toast("Match ended")
        elif self.link:
            self.link.end_match()

    def open_boards(self) -> None:
        self.menu_open = False
        self.view = "boards"

    def pick_board(self, board_id: str) -> Callable[[], None]:
        def act() -> None:
            self.view = "main"
            if self.link:
                self.link.choose_board(board_id)
                self.toast("Board changed")
        return act

    def retry_now(self) -> None:
        if self.link:
            self.link.retry_now()

    def hide_login(self) -> None:
        self.login_hidden = True
        self.view = "main"

    def show_login(self) -> None:
        self.login_hidden = False
        self.view = "main"

    def sign_in_again(self) -> None:
        """Forget the stored login and show a new sign-in code."""
        self.menu_open = False
        if self.link:
            self.link.sign_out()
            self.link.retry_now()

    def sign_out(self) -> None:
        self.menu_open = False
        self.view = "main"
        if self.link:
            self._forget_identity()
            self.link.sign_out()
            self.toast("Signed out")

    # --- main loop --------------------------------------------------------------------------------
    def run(self) -> None:
        self.open_display()
        clock = pygame.time.Clock()
        started = steady.now()
        while True:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE):
                    return
                if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                    self.active_at = steady.now()
                    if self.dimmed:  # the first tap only wakes the picture up
                        self.wake()
                        self.pressed = Button((0, 0, 0, 0), "", lambda: None)
                        continue
                    p = self.to_canvas(ev.pos)
                    self.finger = p
                    # the last drawn button is on top
                    self.pressed = next((b for b in reversed(self.buttons) if b.rect.collidepoint(p)), None)
                    if getattr(self.pressed, "wheel", False):
                        self.wheel_grab(p)
                    if self.pressed is None and self.fix is not None:
                        self.fix = None
                        self.pressed = Button((0, 0, 0, 0), "", lambda: None)  # this tap only closes the panel
                    if self.pressed is None and self.menu_open:
                        self.menu_open = False
                        self.confirm_end = False
                    if self.pressed is None and self.player_edit is not None:
                        self.player_edit = None
                    if self.in_match_view and not self.menu_open and self.fix is None:
                        # any tap on the scoreboard brings up the controls (and keeps them up)
                        self.controls_until = steady.now() + CONTROLS_SHOW
                    self.dirty = True
                elif ev.type == pygame.MOUSEMOTION and getattr(self.pressed, "wheel", False):
                    self.finger = self.to_canvas(ev.pos)  # the number wheel follows the finger
                    self.wheel_drag(self.finger)
                    self.dirty = True
                elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
                    p = self.to_canvas(ev.pos)
                    self.finger = p
                    b, self.pressed = self.pressed, None
                    if getattr(b, "wheel", False):
                        self.wheel_release(p)  # also when the finger ends up beside the wheel
                    elif b and b.rect.collidepoint(p):
                        before = self.confirm
                        b.action()
                        if self.confirm and self.confirm == before:
                            self.confirm = ""  # another tap cancels a pending "Tap again"
                    elif self.confirm:
                        self.confirm = ""
                    self.dirty = True
                elif ev.type in (pygame.WINDOWEXPOSED, pygame.VIDEOEXPOSE):
                    self.dirty = True

            now = steady.now()
            if self.demo and self.demo.tick(now):
                self.dirty = True
            if self.shared.version != self.seen[0] or (self.demo and self.demo.version != self.seen[1]):
                self.dirty = True
                sh = self.shared
                activity = (sh.status, sh.board_status, sh.match_id, sh.match, sh.login, sh.starting,
                            self.demo.version if self.demo else -1)
                if len(activity) != len(self.activity_seen) or any(
                        a is not b for a, b in zip(activity, self.activity_seen)):
                    self.activity_seen = activity  # a dart, a new match, sign-in ...: the picture wakes up
                    self.active_at = now
                    self.wake()
            if self.link:
                real = self.shared.status
                if real == "online":
                    self.assume_until = 0.0
                    if self.pending_start is not None:
                        st, self.pending_start = self.pending_start, None
                        self.link.start_match(st)
                    self._save_identity()
                elif real == "login":
                    self.assume_until, self.pending_start = 0.0, None  # needs a real sign-in: show it
                elif self.pending_start is not None and now >= self.assume_until:
                    self.pending_start = None
                    self.toast("No connection - the match did not start", ok=False)
                    self.dirty = True
                if self.pending_start is not None or self.shared.starting:
                    self.dirty = True  # the loading animation moves
            dim_after = self.setup.get("dim_after", DIM_AFTER)
            if (not self.dimmed and dim_after and now - self.active_at > dim_after * 60
                    and self.pressed is None and not self.wheel_busy() and not self.power_msg
                    and not (self.in_match_view and self.setup.get("match_bright", True))):
                self.dimmed = True
                self.dirty = True
            if system.status.version != self.sys_seen:
                self.sys_seen = system.status.version
                if system.status.message:
                    msg, ok = system.status.message
                    system.status.message = None
                    self.toast(msg, ok)
                    if not ok:
                        self.power_msg = ""  # restart/shut down refused: back to the screen
                self.dirty = True
            if wifi.state != self.net_seen:
                came_up = self.net_seen[0] in ("none", "unknown") and wifi.state[0] not in ("none", "unknown")
                self.net_seen = wifi.state
                self.dirty = True
                if came_up and self.shared.status == "offline":
                    self.retry_now()
            if self.controls_until and now >= self.controls_until:
                self.controls_until = 0.0
                self.dirty = True
            if int(time.time()) != self.last_second:  # the shown clock's second (real time)
                self.last_second = int(time.time())
                if self.last_second % 60 == 0 and self.wanted_mode() != MODE:
                    set_theme(THEME, self.wanted_mode())  # "By time": day or evening has begun
                    self.dirty = True
                if self.last_second % 10 == 0 and (self.view in ("settings", "wifi") or (
                        self.view == "keyboard" and self.kb.get("purpose") == "wifi")):
                    system.hold_portal()  # Wi-Fi settings open: the setup portal keeps its own Wi-Fi closed
                # once a second only for the clock and the timers; a quiet scoreboard is not redrawn
                toast = self.shared.toast
                if (not self.in_match_view or self.controls_until > now - 1.5 or self.view == "keyboard" or self.dimmed
                        or (toast and not toast[1] and now - toast[2] < 4)):
                    self.dirty = True

            if self.wheel_step(now):
                self.dirty = True

            if self.dirty:
                self.seen = (self.shared.version, self.demo.version if self.demo else -1)
                self.draw(now)
                self.present()
                self.dirty = False
                if not self.background_started:
                    self.start_background()

            if self.args.snapshot and now - started >= self.args.after:
                pygame.image.save(self.canvas, self.args.snapshot)
                return
            clock.tick(50 if self.wheel_busy() else 20)  # smooth while the wheel moves, light otherwise

    # --- screens ----------------------------------------------------------------------------------
    def draw(self, now: float) -> None:
        c = self.canvas
        paint_background(c)
        self.buttons = []
        if self.power_msg:  # the Pi is going down: just say so
            text(c, self.power_msg, 64, DIM, (W // 2, H // 2), "center")
            return
        s = self.shared
        with s.lock:
            match = dict(s.match) if s.match else None
            status, status_text, login = s.status, s.status_text, s.login
            signed_out = s.signed_out
            board_name, board_status, user = s.board_name, s.board_status, s.user
            boards, board_id, starting = list(s.boards), s.board_id, s.starting
            toast, ended_at = s.toast, s.match_ended_at
        if self.demo:
            match, status, status_text, board_name, board_status = self.demo.state(), "online", "Demo", "Demo board", "Throw"
        elif match and ended_at and now - ended_at > KEEP_FINISHED:
            with s.lock:
                if s.match_ended_at == ended_at:
                    s.match, s.match_ended_at = None, 0.0
            match = None

        self.assumed = False
        if self.link and not self.demo and status in ("starting", "connecting", "offline") and now < self.assume_until:
            status, self.assumed = "online", True  # looks ready while it connects (see __init__)
        starting = starting or self.pending_start is not None
        self.match_running = bool(match)
        self.in_match_view = False
        if status != "login":
            self.login_hidden = False  # next time sign-in is needed, it shows again
        if status == "login" and login and not self.demo and not self.login_hidden \
                and self.view not in ("keyboard", "settings", "wifi", "software", "energy"):
            self.draw_login(login, signed_out)
        elif self.view == "setup":
            self.draw_setup(user or "You", starting)
        elif self.view == "keyboard":
            self.draw_keyboard()
        elif self.view == "rules":
            self.draw_rules()
        elif self.view == "boards":
            self.draw_boards(boards, board_id)
        elif self.view == "settings":
            self.draw_settings(user, status, boards)
        elif self.view == "wifi":
            self.draw_wifi()
        elif self.view == "software":
            self.draw_software()
        elif self.view == "energy":
            self.draw_energy()
        elif starting:
            text(c, "Starting the match ...", 60, TEXT, (W // 2, H // 2 - 50), "center")
            spinner(c, (W // 2, H // 2 + 60), 34, now)
        elif match:
            self.in_match_view = True
            self.takeout = "takeout" in (board_status or "").lower()
            self.draw_match(build_view(match), status, now)
        else:
            self.draw_idle(status, status_text, board_name, board_status, user)
            if status == "online" and not self.assumed and not self.demo and match is None:
                self._save_start_picture(status, status_text, board_name, board_status, user)
        if not self.in_match_view:
            self.fix = None
        if not (self.menu_open and self.match_running):
            self.confirm_end = False

        if self.view == "setup" and self.player_edit is not None:
            self.draw_player_popup(user or "You")
        if self.menu_open:
            self.draw_menu()
        # Only problems get a bubble; "Next player", "Game on" and the like are not shown.
        # In Settings a good result is shown too (Wi-Fi connected, time synced), since you are waiting for it.
        if toast and now - toast[2] < 2.5 and (not toast[1] or self.view in ("settings", "wifi", "software")):
            self.draw_toast(toast[0], toast[1])

    def draw_header_right(self, status: str) -> None:
        c = self.canvas
        if (self.view == "main" and not self.match_running and status != "login") or self.view in ("settings", "wifi", "software", "setup", "rules", "keyboard"):
            return  # the start screen is full screen: clock, network and menu live in its cards
        color = GREEN if status == "online" else AMBER if status in ("connecting", "login", "starting") else RED
        menu = Button((W - 64, 4, 58, 44), "...", self.open_menu, color=BG, text_color=DIM, size=40)
        self.buttons.append(menu)
        menu.draw(c, self.is_pressed(menu))
        clock_rect = text(c, time.strftime("%H:%M"), 36, DIM, (W - 74, HEADER_H // 2 + 2), "midright")
        network_icon(c, (clock_rect.left - 30, HEADER_H // 2 - 2))
        if status != "online":  # Autodarts itself is not reachable
            pygame.draw.circle(c, color, (clock_rect.left - 62, HEADER_H // 2), 7)

    def open_menu(self) -> None:
        self.menu_open = not self.menu_open

    def draw_menu(self) -> None:
        c = self.canvas
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 170))
        c.blit(shade, (0, 0))
        items = []
        if self.match_running:
            items.append(("Tap again to END the match" if self.confirm_end else "End match", self.end_match,
                          BUST_BG if self.confirm_end else BTN))
        else:
            items.append(("New match", lambda: (self.open_menu(), self.open_setup()), BTN))
        if len(self.shared.boards) > 1 and not self.demo:
            items.append(("Choose board", self.open_boards, BTN))
        items.append(("Sign out / other account", self.sign_out, BTN))
        if not ON_PI:
            items.append(("Quit", lambda: pygame.event.post(pygame.event.Event(pygame.QUIT)), BTN))
        box = pygame.Rect(W - 420, 56, 408, 14 + 70 * len(items))
        draw_card(c, box, 16)
        for i, (label, act, color) in enumerate(items):
            b = Button((box.x + 14, box.y + 14 + i * 70, box.w - 28, 60), label, act, color=color, size=34)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))

    def draw_toast(self, msg: str, ok: bool) -> None:
        c = self.canvas
        f = font(36)
        w = min(W - 80, f.size(msg)[0] + 60)
        r = pygame.Rect(0, 0, w, 60)
        r.center = (W // 2, BUTTONS_Y - 40)
        round_rect(c, (7, 120, 75) if ok else BUST_BG, r, 30)
        text(c, msg, 36, ON_DARK, r.center, "center", w - 30)

    # Idle: no match on the board
    def draw_idle(self, status: str, status_text: str, board_name: str, board_status: str, user: str) -> None:
        if status == "offline" and steady.now() - self.started_at < 60 and wifi.state[0] in ("none", "unknown"):
            status, status_text = "connecting", "Waiting for the network"
        """Start screen: a big New match card, the time, and who / which board / connection."""
        c = self.canvas
        online = status == "online"

        # New match: the big card
        hero = pygame.Rect(16, 16, 616, 568)
        if online:
            c.blit(hero_surface(hero.w, hero.h), hero)
        else:
            draw_card(c, hero, 22)
        sub = HERO_SUB if online else FAINT
        x = hero.x + 36
        tag = pygame.Rect(x, hero.y + 34, 84, 40)
        round_rect(c, _mix(HERO_GRAD[0] if HERO_GRAD else HERO, (255, 255, 255), 0.16) if online else BTN, tag, 20)
        text(c, "X01", 28, ON_DARK if online else DIM, tag.center, "center", weight="semibold")
        text(c, "New match", 118, ON_DARK if online else FAINT, (x - 4, hero.y + 92), max_w=hero.w - 72,
             weight="bold")
        st = self.setup
        first = (f"First to {st['sets']} set{'s' if st['sets'] > 1 else ''}" if st["mode"] == "sets"
                 else f"First to {st['legs']} leg{'s' if st['legs'] > 1 else ''}")
        text(c, f"{st['base']}  ·  {st['out']} out  ·  {first}", 34, sub, (x, hero.y + 214), max_w=hero.w - 72)
        people = ", ".join(lang.tr(player_label(p, user or "You")) for p in st["players"]) or "No players yet"
        text(c, people, 30, sub, (x, hero.y + 256), max_w=hero.w - 72)
        if online:
            gear_x = hero.right - 36 - 84  # same margin right as left
            # on the blue card the main button is white in every look
            on_card, on_card_text = (248, 250, 255), ON_CARD_TEXT  # white on the coloured card in every look
            go = Button((x, hero.bottom - 176, gear_x - 16 - x, 84), "Start", self.open_setup, color=on_card,
                        text_color=on_card_text, size=46)
            gear = Button((gear_x, hero.bottom - 176, 84, 84), "", self.open_rules, color=on_card)
            self.buttons.append(Button(hero, "", self.open_setup))  # the whole card opens the players
            self.buttons.append(go)
            self.buttons.append(gear)
            go.draw(c, self.is_pressed(go) or self.is_pressed(Button(hero, "", None)))
            gear.draw(c, self.is_pressed(gear))
            gear_icon(c, gear.rect.center, 26, on_card_text, BTN_DOWN if self.is_pressed(gear) else gear.color)
            text(c, "Other games: start them on your phone - this screen follows along.", 26, sub,
                 (x, hero.bottom - 50), max_w=hero.w - 72)
        else:
            text(c, "Connect to Autodarts to start a match", 32, DIM, (x, hero.bottom - 120), max_w=hero.w - 72)

        # The time
        right = pygame.Rect(648, 16, W - 648 - 16, 0)
        clock = pygame.Rect(right.x, right.y, right.w, 252)
        draw_card(c, clock, 22)
        if not self.picture_only:  # the boot picture has no time: it would be wrong
            digits = big_number(time.strftime("%H:%M"), clock.w - 56, 112, TEXT, stretch=1.0, weight="display")
            c.blit(digits, digits.get_rect(midtop=(clock.centerx, clock.y + 66)))
            text(c, time.strftime("%A, %d %B"), 30, DIM, (clock.centerx, clock.bottom - 36), "center", clock.w - 30)

        # Account and board, or what is wrong and what to do
        card = pygame.Rect(right.x, clock.bottom + 16, right.w, hero.bottom - clock.bottom - 16)
        draw_card(c, card, 22)
        cx = card.x + 24
        if online:
            if self.assumed and not self.picture_only:  # still connecting at start-up: the only sign is a small quiet dot, no red icon
                pygame.draw.circle(c, FAINT, (card.right - 30, card.y + 28), 6)
            elif wifi.state[0] == "none":
                no_signal_icon(c, (card.right - 40, card.y + 36))
            av = (card.centerx, card.y + 82)
            self.draw_avatar(av, 46, user)
            text(c, user or "Signed in", 44, TEXT, (card.centerx, card.y + 166), "center", card.w - 40)
            self.buttons.append(Button(card, "", self.open_settings))  # the whole card
            menu = Button((cx, card.bottom - 80, card.w - 48, 60), "Settings", self.open_settings, size=34)
            self.buttons.append(menu)
            menu.draw(c, self.is_pressed(menu) or self.is_pressed(Button(card, "", None)))
        else:
            settings = Button((cx, card.bottom - 80, card.w - 48, 60), "Settings", self.open_settings, size=34)
            if status == "login":
                text(c, "Not signed in", 38, AMBER, (cx, card.y + 30), max_w=card.w - 48)
                text(c, "Sign in to start matches", 26, DIM, (cx, card.y + 76), max_w=card.w - 48)
                b = Button((cx, card.y + 124, card.w - 48, 66), "Sign in", self.show_login, color=PRIMARY,
                           text_color=PRIMARY_ON, size=36)
                self.buttons.append(b)
                b.draw(c, self.is_pressed(b))
                self.buttons.append(settings)
                settings.draw(c, self.is_pressed(settings))
                return
            head = "No connection" if status == "offline" else "Connecting ..."
            hx = cx
            if status == "offline":
                no_signal_icon(c, (cx + 20, card.y + 46))
                hx = cx + 56
            text(c, head, 38, RED if status == "offline" else AMBER, (hx, card.y + 30), max_w=card.right - 24 - hx)
            text(c, "Check the network or try again" if status == "offline" else (status_text or "Please wait"),
                 26, DIM, (cx, card.y + 76), max_w=card.w - 48)
            b = Button((cx, card.y + 124, card.w - 48, 66), "Try again", self.retry_now, color=PRIMARY,
                       text_color=PRIMARY_ON, size=36)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))
            half = (card.w - 48 - 12) // 2
            sure = self.confirm == "signinagain"
            b2 = Button((cx, card.bottom - 80, half, 60), "Tap again" if sure else "Sign in again",
                        self.tap_twice("signinagain", self.sign_in_again), color=BUST_BG if sure else BTN, size=30)
            settings.rect = pygame.Rect(cx + half + 12, card.bottom - 80, half, 60)
            for b in (b2, settings):
                self.buttons.append(b)
                b.draw(c, self.is_pressed(b))

    def choice_row(self, y: int, label: str, key: str, options: list, x0: int = 200, w: int = 150,
                   h: int = 74, size: int = 40) -> None:
        """A label and a row of buttons; the chosen one is green."""
        c = self.canvas
        text(c, label, 36, DIM, (24, y + h // 2), "midleft", x0 - 34)
        for i, (shown, value) in enumerate(options):
            on = self.setup[key] == value
            b = Button((x0 + i * (w + 10), y, w, h), shown, self.set_option(key, value),
                       color=SELECT if on else BTN, text_color=TEXT if on else DIM, size=size)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))

    def counter(self, x: int, y: int, key: str, top: int, unit: str, value_w: int = 170, h: int = 74) -> int:
        """[-] value [+] ; returns the x after it."""
        c = self.canvas
        n = self.setup[key]
        minus = Button((x, y, 74, h), "-", self.step(key, -1, top), size=56,
                       text_color=TEXT if n > 1 else FAINT)
        draw_card(c, (x + 80, y, value_w, h), 14)
        text(c, f"{n} {unit}{'s' if n != 1 else ''}", 40, TEXT, (x + 80 + value_w // 2, y + h // 2), "center",
             value_w - 10)
        plus = Button((x + 86 + value_w, y, 74, h), "+", self.step(key, +1, top), size=56,
                      text_color=TEXT if n < top else FAINT)
        for b in (minus, plus):
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))
        return x + 160 + value_w

    def initial_badge(self, center, r: int, name: str, color) -> None:
        pygame.draw.circle(self.canvas, color, center, r)
        text(self.canvas, (name or "?")[:1].upper(), int(r * 1.2), readable(color), (center[0], center[1] + 2), "center")

    def draw_setup(self, me: str, starting: bool) -> None:
        """Who plays: the line-up on the left (tap to edit), adding on the right, Start match below."""
        c = self.canvas
        st = self.setup
        players = st["players"]
        self.screen_title("Players", self.close_view)
        pill = pygame.Rect(0, 0, 96, 40)
        pill.midleft = (340, 40)
        draw_card(c, pill, 20)
        text(c, f"{len(players)} / {MAX_PLAYERS}", 28, DIM, pill.center, "center")

        # In this match: the throwing order
        left = pygame.Rect(16, 84, 520, 372)
        draw_card(c, left, 22)
        text(c, "In this match", 28, DIM, (left.x + 24, left.y + 18))
        if not players:
            text(c, "Add players on the right", 32, FAINT, left.center, "center")
        rh, gap = (50 if len(players) <= 5 else 44), 6  # six rows still fit the card
        for k, p in enumerate(players):
            r = pygame.Rect(left.x + 12, left.y + 56 + k * (rh + gap), left.w - 24, rh)
            b = Button(r, "", self.edit_player(k))
            self.buttons.append(b)
            round_rect(c, BTN_DOWN if self.is_pressed(b) else BTN, r, 14)
            text(c, str(k + 1), 26, FAINT, (r.x + 22, r.centery), "center")
            av = (r.x + 66, r.centery)
            name = player_label(p, me)
            if p["kind"] == "me":
                self.draw_avatar(av, 19, me)
                tag = "You"
            elif p["kind"] == "bot":
                self.initial_badge(av, 19, "B", BOT_BG)
                tag = lang.tr("Bot") + f"  ·  Ø {bot_average(p['level'])}" + ("  ·  fast" if p.get("speed") == "fast" else "")
                name = lang.tr("Bot") + f" {p['level']}"
            else:
                self.initial_badge(av, 19, name, (77, 82, 93))
                tag = "Guest"
            text(c, name, 34, TEXT, (r.x + 98, r.centery + 1), "midleft", r.w - 300)
            text(c, tag, 24, DIM, (r.right - 18, r.centery + 1), "midright", 190)

        # Add
        right = pygame.Rect(left.right + 16, 84, W - left.right - 32, 372)
        draw_card(c, right, 22)
        text(c, "Add", 28, DIM, (right.x + 24, right.y + 18))
        if len(players) >= MAX_PLAYERS:
            text(c, lang.tr("Full") + f"  ({MAX_PLAYERS} " + lang.tr("players") + ")", 32, FAINT, right.center, "center")
        else:
            bw = (right.w - 48 - 12) // 2
            new = self.add_button((right.x + 24, right.y + 56, bw, 64), "+ New player",
                                  lambda: self.open_keyboard(None), SELECT, TEXT, 32)
            self.add_button((new.rect.right + 12, right.y + 56, bw, 64), "+ Bot", self.add_bot, BOT_BG, TEXT, 32)
            y = right.y + 140
            chips = [n for n in st.get("recent", []) if n.lower() not in {x.lower() for x in self.player_names()}]
            if not any(p["kind"] == "me" for p in players):
                chips.insert(0, None)  # yourself, if you took yourself out
            if chips:
                text(c, "Recent", 24, FAINT, (right.x + 24, y))
                y += 32
            x, chh = right.x + 24, 54
            for n in chips:
                label = (me or "Me") if n is None else n
                cw = min(right.w - 48, font(30).size(label)[0] + 76)
                if x + cw > right.right - 24:
                    x, y = right.x + 24, y + chh + 10
                if y + chh > right.bottom - 16:
                    break
                r = pygame.Rect(x, y, cw, chh)
                b = Button(r, "", self.add_me if n is None else self.add_recent(n))
                self.buttons.append(b)
                round_rect(c, BTN_DOWN if self.is_pressed(b) else BTN, r, chh // 2)
                if n is None:
                    self.draw_avatar((r.x + 27, r.centery), 18, me)
                else:
                    self.initial_badge((r.x + 27, r.centery), 18, n, (77, 82, 93))
                text(c, label, 30, TEXT, (r.x + 54, r.centery + 1), "midleft", cw - 66)
                x += cw + 10

        y = 472
        ok = bool(players) and not starting
        go = Button((16, y, W - 32, H - y - 16), "Starting ..." if starting else "Start match",
                    self.start_match if ok else (lambda: None), color=PRIMARY if players else BTN,
                    text_color=PRIMARY_ON if players else FAINT, size=54)
        self.buttons.append(go)
        go.draw(c, self.is_pressed(go))

    def draw_player_popup(self, me: str) -> None:
        c = self.canvas
        i = self.player_edit
        players = self.setup["players"]
        if i is None or i >= len(players):
            self.player_edit = None
            return
        p = players[i]
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 170))
        c.blit(shade, (0, 0))
        rows_n = (1 if i > 0 else 0) + 1 + (1 if p["kind"] == "guest" else 0)
        height = 100 + (166 if p["kind"] == "bot" else 0) + rows_n * 78 + 96
        box = pygame.Rect(W // 2 - 300, (H - height) // 2, 600, height)
        draw_card(c, box, 18)
        title = player_label(p, me) if p["kind"] != "bot" else f"Bot  ·  average {bot_average(p['level'])}"
        text(c, title, 44, TEXT, (box.centerx, box.y + 44), "center", box.w - 40, weight="bold")
        rows = []
        if p["kind"] == "bot":
            y = box.y + 92
            text(c, "Level", 34, DIM, (box.x + 30, y + 35), "midleft")
            minus = Button((box.x + 150, y, 80, 70), "-", self.player_action("level-"), size=56)
            round_rect(c, BG, (box.x + 238, y, 150, 70), 14)
            text(c, str(p["level"]), 48, TEXT, (box.x + 313, y + 35), "center")
            plus = Button((box.x + 396, y, 80, 70), "+", self.player_action("level+"), size=56)
            speed = Button((box.x + 150, y + 82, 326, 64), "Fast throws" if p.get("speed") == "fast" else
                           "Realistic speed", self.player_action("speed"), size=34)
            text(c, "Speed", 34, DIM, (box.x + 30, y + 82 + 32), "midleft")
            for b in (minus, plus, speed):
                self.buttons.append(b)
                b.draw(c, self.is_pressed(b))
            y_btn = y + 166
        else:
            y_btn = box.y + 100
            if p["kind"] == "guest":
                rows.append(("Change name", self.player_action("rename"), BTN))
        if i > 0:
            rows.append(("Throws first", self.player_action("first"), BTN))
        rows.append(("Remove", self.player_action("remove"), BUST_BG))
        for k, (label, act, color) in enumerate(rows):
            b = Button((box.x + 30, y_btn + k * 78, box.w - 60, 66), label, act, color=color, size=38)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))
        done = Button((box.x + 30, box.bottom - 82, box.w - 60, 64), "Done", self.player_action("close"),
                      color=PRIMARY, text_color=PRIMARY_ON, size=38)
        self.buttons.append(done)
        done.draw(c, self.is_pressed(done))

    def draw_keyboard(self) -> None:
        c = self.canvas
        kb = self.kb
        wifi_pw = kb.get("purpose") == "wifi"
        self.add_button((16, 12, 150, 56), "Cancel", self.key_special("cancel"), size=34)
        purpose = kb.get("purpose")
        title = (lang.tr("Password for") + f" {kb['ssid']}" if wifi_pw else
                 "Autodarts username or email" if purpose == "user" else
                 lang.tr("Password for") + f" {self.login_user}" if purpose == "pass" else
                 "Player name" if kb["index"] is None else "Change name")
        text(c, title, 40, TEXT, (190, 40), "midleft", W - 210)
        field = pygame.Rect(16, 84, W - 32, 76)
        draw_card(c, field, 14)
        round_rect(c, EDGE_ACTIVE, field, 14, width=3)
        shown = kb["text"]
        if purpose == "pass" and shown:  # hidden, except the last character to check what was typed
            shown = "•" * (len(shown) - 1) + shown[-1]
        shown += "|"
        text(c, shown, 50, TEXT, (field.x + 20, field.centery), "midleft", field.w - 40)

        # Names used before, one tap each
        used = {n.lower() for n in self.player_names()}
        x = 16
        for name in ([] if wifi_pw or purpose in ("user", "pass") else
                     [r for r in self.setup.get("recent", []) if r.lower() not in used]):
            wdt = font(32).size(name)[0] + 44
            if x + wdt > W - 16:
                break
            b = Button((x, 178, wdt, 54), name, self.use_name(name), color=PANEL, size=32)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))
            x += wdt + 10

        self.draw_keys(kb, wifi_pw)

    def draw_keys(self, kb: dict, wifi_pw: bool) -> None:
        """The keys, Gboard-like: three rows, then ?123 / comma / space / dot / tick. A pressed key shows
        its character bigger above the finger."""
        c = self.canvas
        top = 288
        pygame.draw.rect(c, KB_BG, (0, top, W, H - top))
        sym = kb.get("sym") or 0
        rows = [KB_LETTERS, KB_SYMBOLS, KB_SYMBOLS2][sym]
        g, kh = 6, 64
        kw = (W - 16 - 10 * g) // 11
        y0 = top + 10
        bubble = None

        def key(rect, label, act, color=KEY, text_color=TEXT, size=38):
            b = Button(rect, label, act, color=color, text_color=text_color, size=size)
            self.buttons.append(b)
            round_rect(c, BTN_DOWN if self.is_pressed(b) else color, b.rect, 10)
            if label:
                text(c, label, size, text_color, b.rect.center, "center", b.rect.w - 8)
            return b

        for r, row in enumerate(rows[:2]):
            x0 = (W - (len(row) * (kw + g) - g)) // 2
            for i, ch in enumerate(row):
                label = ch.upper() if kb["shift"] and not sym else ch
                b = key((x0 + i * (kw + g), y0 + r * (kh + g), kw, kh), label, self.key(ch.upper() if not sym else ch))
                if self.is_pressed(b):
                    bubble = (b.rect, label)

        # third row: shift (or the symbol page switch), letters, backspace
        y = y0 + 2 * (kh + g)
        row = rows[2]
        wide = int(kw * 1.5)
        total = 2 * wide + len(row) * (kw + g) + g
        x = (W - total) // 2
        if sym:
            key((x, y, wide, kh), "1/2" if sym == 1 else "2/2", self.key_special("page"), KEY_DARK, TEXT, 30)
        else:
            on = kb["shift"]
            b = key((x, y, wide, kh), "", self.key_special("shift"), TEXT if on else KEY_DARK)
            key_icon(c, "shift", b.rect.center, KB_BG if on else TEXT, filled=on)
        x += wide + g
        for ch in row:
            label = ch.upper() if kb["shift"] and not sym else ch
            b = key((x, y, kw, kh), label, self.key(ch.upper() if not sym else ch))
            if self.is_pressed(b):
                bubble = (b.rect, label)
            x += kw + g
        b = key((x, y, wide, kh), "", self.key_special("del"), KEY_DARK)
        key_icon(c, "back", b.rect.center, TEXT)

        # bottom row
        y += kh + g
        purpose = kb.get("purpose")
        small = "@" if purpose == "user" else "," if wifi_pw or purpose == "pass" else "-"
        ready = len(kb["text"]) >= 8 if wifi_pw else bool(kb["text"].strip())
        x = 8
        key((x, y, wide, kh), "ABC" if sym else "?123", self.key_special("sym"), KEY_DARK, TEXT, 30)
        x += wide + g
        b = key((x, y, kw, kh), small, self.key(small))
        if self.is_pressed(b):
            bubble = (b.rect, small)
        x += kw + g
        space_w = W - 8 - x - (kw + g) - (wide + g)
        key((x, y, space_w, kh), "", self.key(" "))
        x += space_w + g
        b = key((x, y, kw, kh), ".", self.key("."))
        if self.is_pressed(b):
            bubble = (b.rect, ".")
        x += kw + g
        ok = Button((x, y, wide, kh), "", self.key_special("ok"))
        self.buttons.append(ok)
        round_rect(c, BTN_DOWN if self.is_pressed(ok) else (SELECT if ready else KEY_DARK), ok.rect, kh // 2)
        key_icon(c, "ok", ok.rect.center, TEXT if ready else DIM)

        if bubble:  # the pressed character, big, above the key
            r, label = bubble
            pop = pygame.Rect(0, 0, r.w + 20, 96)
            pop.midbottom = (r.centerx, r.top - 4)
            pop.clamp_ip(pygame.Rect(0, 0, W, H))
            round_rect(c, KEY_POP, pop, 14)
            text(c, label, 64, TEXT, pop.center, "center")

    def draw_rules(self) -> None:
        """All match options on one screen (opened with the gear)."""
        c = self.canvas
        st = self.setup
        self.screen_title("Match settings  ·  X01", self.close_rules)
        h, step, y = 62, 72, 84
        self.choice_row(y, "Score", "base", [(str(v), v) for v in (121, 170, 301, 501, 701, 901)], w=124, h=h)
        y += step
        text(c, "First to", 36, DIM, (24, y + h // 2), "midleft")
        if st["mode"] == "sets":
            x = self.counter(200, y, "sets", MAX_SETS, "set", value_w=124, h=h)
            text(c, "of", 32, DIM, (x + 14, y + h // 2), "midleft")
            self.counter(x + 50, y, "legs", MAX_LEGS, "leg", value_w=124, h=h)
            toggle = Button((W - 110, y, 98, h), "Sets", self.set_option("mode", "legs"), color=SELECT, size=34)
        else:
            self.counter(200, y, "legs", MAX_LEGS, "leg", h=h)
            toggle = Button((W - 230, y, 218, h), "+ Sets", self.set_option("mode", "sets"), color=BG,
                            text_color=DIM, size=34)
        self.buttons.append(toggle)
        toggle.draw(c, self.is_pressed(toggle))
        modes = [("Straight", "Straight"), ("Double", "Double"), ("Master", "Master")]
        for label, key, options, w in (
                ("In", "in", modes, 200), ("Out", "out", modes, 200),
                ("Bull-off", "bulloff", [("None", "Off"), ("Normal", "Normal"), ("PDC", "Official")], 200),
                ("Bull", "bull", [("25 / 50", "25/50"), ("50 / 50", "50/50")], 200),
                ("Max rounds", "rounds", [(str(v), v) for v in (15, 20, 50, 80)], 145)):
            y += step
            self.choice_row(y, label, key, options, w=w, h=h)

    def draw_boards(self, boards: list, current: str) -> None:
        c = self.canvas
        text(c, "Which board is this?", 40, TEXT, (24, HEADER_H // 2 + 2), "midleft")
        for i, bd in enumerate(boards[:5]):
            on = bd["id"] == current
            b = Button((40, 70 + i * 86, W - 80, 74), bd["name"] + ("   (in use)" if on else ""), self.pick_board(bd["id"]),
                       color=SELECT if on else BTN, size=40)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))
        back = Button((40, H - 84, 300, 72), "Back", self.close_view, size=40)
        self.buttons.append(back)
        back.draw(c, self.is_pressed(back))

    def draw_avatar(self, center, r: int, user: str) -> None:
        """The account's profile picture in a circle; the first letter of the name until it is loaded."""
        data = self.shared.avatar
        img = None
        if data:
            key = (id(data), r)
            img = self.avatar_cache.get(key)
            if img is None:
                try:
                    import io
                    pic = pygame.image.load(io.BytesIO(data))
                    side = min(pic.get_size())  # the middle square, shrunk to the circle
                    pic = pic.subsurface(pygame.Rect(0, 0, side, side).move((pic.get_width() - side) // 2,
                                                                           (pic.get_height() - side) // 2))
                    pic = pygame.transform.smoothscale(pic.convert_alpha(), (2 * r, 2 * r))
                    mask = pygame.Surface((2 * r, 2 * r), pygame.SRCALPHA)
                    pygame.draw.circle(mask, (255, 255, 255, 255), (r, r), r)
                    pic.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
                    img = pic
                except (pygame.error, ValueError) as e:
                    log.info("Profile picture not usable: %s", e)
                    img = False
                self.avatar_cache = {k: v for k, v in self.avatar_cache.items() if k[0] == id(data)}
                self.avatar_cache[key] = img
        if img:
            self.canvas.blit(img, img.get_rect(center=center))
        else:
            pygame.draw.circle(self.canvas, SELECT, center, r)
            text(self.canvas, (user or "?")[:1].upper(), int(r * 1.3), readable(SELECT), (center[0], center[1] + 3), "center")

    # --- settings ---------------------------------------------------------------------------------
    def open_settings(self) -> None:
        self.menu_open = False
        self.confirm = ""
        self.view = "settings"
        system.run(lambda: (system.check_clock(), system.scan())[1], "check")

    def settings_back(self) -> None:
        self.confirm = ""
        self.view = "main"

    def tap_twice(self, key: str, act: Callable[[], None]) -> Callable[[], None]:
        """Changes that are hard to undo from the board need a second tap."""
        def run() -> None:
            if self.confirm == key:
                act()
                self.confirm = ""
            else:
                self.confirm = key
        return run

    def wanted_mode(self, now: Optional[float] = None) -> str:
        """dark or light: the setting, or for "By time" the hour of the day."""
        mode = self.setup.get("colors", "dark")
        if mode == "auto":
            hour = time.localtime(now).tm_hour
            return "light" if DAY_HOURS[0] <= hour < DAY_HOURS[1] else "dark"
        return mode if mode in ("dark", "light") else "dark"

    def set_mode(self, mode: str) -> Callable[[], None]:
        def run() -> None:
            self.setup["colors"] = mode
            self._save_setup()
            set_theme(THEME, self.wanted_mode())
        return run

    def set_look(self, name: str) -> Callable[[], None]:
        def run() -> None:
            set_theme(name, self.wanted_mode())
            self.setup["theme"] = name
            self._save_setup()
        return run

    def look_button(self) -> None:
        """Settings, top right: the look in use; each tap switches to the next one."""
        c = self.canvas
        names = list(THEME_NAMES)
        b = self.add_button((W - 316, 12, 300, 56), "", self.set_look(names[(names.index(THEME) + 1) % len(names)]))
        text(c, "Look", 30, DIM, (b.rect.x + 20, b.rect.centery), "midleft")
        for i, name in enumerate(names):  # one dot per look, the one in use ringed
            p = (b.rect.x + 104 + i * 22, b.rect.centery)
            t = _THEMES[(name, "dark")]
            pygame.draw.circle(c, t["PRIMARY_GRAD"][0] if t["PRIMARY_GRAD"] else t["HERO_GRAD"][0] if t["HERO_GRAD"]
                               else t["PRIMARY"], p, 7)
            if name == THEME:
                pygame.draw.circle(c, TEXT, p, 11, 2)
        text(c, THEME_NAMES[THEME], 32, TEXT, (b.rect.right - 20, b.rect.centery), "midright", 110, weight="semibold")

    def set_language(self, code: str) -> Callable[[], None]:
        def run() -> None:
            lang.set_language(code)
            self.setup["lang"] = code
            self._save_setup()
        return run

    def settings_card(self, r: pygame.Rect, title: str) -> int:
        draw_card(self.canvas, r, 22)
        text(self.canvas, title, 28, DIM, (r.x + 24, r.y + 20))
        return r.x + 24

    def add_button(self, rect, label, act, color=None, text_color=None, size=32) -> Button:
        b = Button(rect, label, act, color=color, text_color=text_color, size=size)
        self.buttons.append(b)
        b.draw(self.canvas, self.is_pressed(b))
        return b

    def back_button(self, back: Callable[[], None]) -> None:
        b = self.add_button((16, 12, 150, 56), "", back)
        key_icon(self.canvas, "chev", (b.rect.x + 34, b.rect.centery), TEXT)
        text(self.canvas, "Back", 34, TEXT, (b.rect.x + 56, b.rect.centery), "midleft", 84, weight="semibold")

    def screen_title(self, title: str, back: Callable[[], None]) -> None:
        self.back_button(back)
        text(self.canvas, title, 46, TEXT, (190, 40), "midleft", weight="bold")

    def draw_settings(self, user: str, status: str, boards: list) -> None:
        c, st = self.canvas, system.status
        self.screen_title("Settings", self.settings_back)
        self.look_button()
        self.software_button()
        cw, ch = (W - 48) // 2, (H - 84 - 32) // 2
        cards = [pygame.Rect(16 + (i % 2) * (cw + 16), 84 + (i // 2) * (ch + 16), cw, ch) for i in range(4)]
        bw = (cw - 48 - 12) // 2

        # Account
        r = cards[0]
        x = self.settings_card(r, "Autodarts account")
        y = r.bottom - 84
        signed_in = bool(user) and status != "login"
        if signed_in:
            self.draw_avatar((x + 34, r.y + 96), 34, user)
            text(c, user, 40, TEXT, (x + 84, r.y + 96), "midleft", cw - 130)
        else:
            text(c, "Not signed in", 38, DIM, (x, r.y + 96), "midleft", cw - 48)
            if self.link:
                self.add_button((x, y, cw - 48, 64), "Sign in", self.show_login, SELECT)
        if self.link and signed_in:
            sure = self.confirm == "signout"
            self.add_button((x, y, bw if len(boards) > 1 else cw - 48, 64),
                            "Tap again" if sure else "Sign out", self.tap_twice("signout", self.sign_out),
                            BUST_BG if sure else BTN)
        if len(boards) > 1:
            self.add_button((x + bw + 12, y, bw, 64), "Change board", self.open_boards)

        # Wi-Fi
        r = cards[1]
        x = self.settings_card(r, "Network")
        active = next((n for n in st.networks if n["active"]), None)
        kind = wifi.state[0]
        network_icon(c, (x + 30, r.y + 92))
        name = active["ssid"] if active else "Cable" if kind == "wired" else "Searching ..." if st.busy else \
            "Not connected"
        text(c, name, 38, TEXT, (x + 76, r.y + 94), "midleft", cw - 120)
        y = r.bottom - 84
        self.add_button((x, y, bw if active else cw - 48, 64), "Wi-Fi networks", self.open_wifi)
        if active:
            sure = self.confirm == "disconnect"
            self.add_button((x + bw + 12, y, bw, 64), "Tap again" if sure else "Disconnect",
                            self.tap_twice("disconnect", lambda: system.run(system.disconnect, "disconnect")),
                            BUST_BG if sure else BTN)

        # Time
        r = cards[2]
        x = self.settings_card(r, "Time")
        clock = big_number(time.strftime("%H:%M:%S"), 230, 56, TEXT, stretch=1.0, weight="display")
        c.blit(clock, (x, r.y + 62))
        off = st.clock_offset
        if st.busy in ("time", "check"):
            line, col = "Checking ...", DIM
        elif off is None:
            line, col = "Not checked", DIM
        elif abs(off) <= 2:
            line, col = "Correct", GREEN
        else:
            line, col = lang.tr("Off by") + f" {abs(off):.0f} s", AMBER
        text(c, line, 30, col, (x + 250, r.y + 90), "midleft", cw - 290)
        y = r.bottom - 84
        busy = st.busy == "time"
        self.add_button((x, y, cw - 48, 64), "Syncing ..." if busy else "Sync time now",
                        (lambda: None) if busy else (lambda: system.run(system.sync_time, "time")))

        # Language and the rest
        r = cards[3]
        x = self.settings_card(r, "Language & power")
        for i, (code, label) in enumerate(lang.LANGUAGES.items()):
            on = lang.current == code
            self.add_button((x + i * (bw + 12), r.y + 60, bw, 60), label, self.set_language(code),
                            SELECT if on else BTN, TEXT if on else DIM)
        y = r.bottom - 84
        tw = (cw - 48 - 24) // 3
        self.add_button((x, y, tw, 64), "Energy", self.open_energy, size=30)
        if ON_PI:  # restart / switch off the Pi, each with a second tap
            for i, (key, label, action, msg) in enumerate((("reboot", "Restart", "reboot", "Restarting ..."),
                                                          ("poweroff", "Shut down", "poweroff", "Shutting down ..."))):
                sure = self.confirm == key  # Restart orange, Shut down red; brighter while it waits for the 2nd tap
                color = (TAKEOUT_EDGE if sure else TAKEOUT_BG) if key == "reboot" else (RED if sure else BUST_BG)
                self.add_button((x + (i + 1) * (tw + 12), y, tw, 64), "Tap again" if sure else label,
                                self.tap_twice(key, self.power(action, msg)), color,
                                (20, 12, 4) if sure and key == "reboot" else TEXT, size=30)
        else:  # on the PC only: close the app
            self.add_button((x + tw + 12, y, cw - 48 - tw - 12, 64), "Quit",
                            lambda: pygame.event.post(pygame.event.Event(pygame.QUIT)), size=30)

    # --- energy: what the screen does when nobody uses it --------------------------------------------
    def open_energy(self) -> None:
        self.confirm = ""
        self.view = "energy"

    def energy_option(self, key: str, value) -> Callable[[], None]:
        def run() -> None:
            self.setup[key] = value
            self._save_setup()
        return run

    def energy_row(self, y: int, label: str, key: str, options: list, w: int, act=None) -> None:
        text(self.canvas, label, 34, DIM, (24, y + 35), "midleft", 206)
        for i, (shown, value) in enumerate(options):
            on = self.setup.get(key) == value
            self.add_button((240 + i * (w + 10), y, w, 70), shown, (act or (lambda v: self.energy_option(key, v)))(value),
                            SELECT if on else BTN, TEXT if on else DIM, size=34)

    def idle_now(self) -> None:
        self.dimmed = True  # the next tap wakes it, as always

    def draw_energy(self) -> None:
        c = self.canvas
        self.screen_title("Energy", self.open_settings)
        self.energy_row(92, "Light / dark", "colors", [("Dark", "dark"), ("Light", "light"), ("By time", "auto")],
                        236, self.set_mode)
        self.energy_row(176, "Idle after", "dim_after",
                        [("1 min", 1), ("5 min", 5), ("15 min", 15), ("30 min", 30), ("Never", 0)], 142)
        self.energy_row(260, "Idle screen", "idle_screen",
                        [("Dimmed", "dim"), ("Big clock", "clock"), ("Black", "black")], 236)
        self.energy_row(344, "In a match", "match_bright", [("Stay bright", True), ("Go idle too", False)], 361)
        text(c, "By time: light from 7:00, dark from 19:00. Idle starts after this long without a tap or a dart;",
             26, DIM, (24, 452), "midleft", W - 48)
        text(c, "a tap or a dart wakes the screen, the first tap only wakes it.", 26, DIM, (24, 484), "midleft", W - 48)
        self.add_button((24, H - 82, 420, 66), "Show idle screen now", self.idle_now, size=32)

    # --- board software updates --------------------------------------------------------------------
    def software_button(self) -> None:
        """Settings, top bar: the board software's version, or "Update ready" when there is a newer one."""
        c = self.canvas
        b = self.add_button((W - 316 - 12 - 250, 12, 250, 56), "", self.open_software)
        if system.update_state().get("available"):
            pygame.draw.circle(c, GREEN, (b.rect.x + 28, b.rect.centery), 8)
            text(c, "Update ready", 32, TEXT, (b.rect.x + 48, b.rect.centery), "midleft", b.rect.w - 62,
                 weight="semibold")
        else:
            text(c, "Software", 30, DIM, (b.rect.x + 20, b.rect.centery), "midleft")
            text(c, VERSION, 32, TEXT, (b.rect.right - 20, b.rect.centery), "midright", 110, weight="semibold")

    def open_software(self) -> None:
        self.confirm = ""
        self.view = "software"
        st = system.update_state()
        if ON_PI and time.time() - st.get("checked", 0) > 600 and not self.software_working(st):
            self.software_do("check")()  # last look is a while ago: look again right away

    def software_back(self) -> None:
        self.confirm = ""
        self.view = "settings"

    @staticmethod
    def software_working(st: dict) -> bool:
        return st.get("phase") in ("downloading", "installing", "restarting") and time.time() - st.get("started", 0) < 1800

    def software_do(self, what: str) -> Callable[[], None]:
        def run() -> None:
            self.sw_asked, self.sw_asked_what = steady.now(), what
            if what == "install":  # after the restart, the scoreboard comes back to this screen
                self.setup["sw_update_at"] = time.time()
                self._save_setup()

            def go() -> None:
                msg, ok = system.start_update(what)
                if not ok:
                    self.sw_asked = 0.0
                    self.toast(msg, False)
            threading.Thread(target=go, name="update", daemon=True).start()
        return run

    def software_status(self, st: dict) -> Tuple[str, str, tuple, Optional[int]]:
        """(headline, second line, colour, progress in % or None) for the software screen."""
        now = steady.now()
        latest, phase = st.get("latest") or "", st.get("phase")
        asked = now - getattr(self, "sw_asked", 0.0) < 20
        what = getattr(self, "sw_asked_what", "")
        if self.software_working(st):
            target = st.get("target") or latest
            if phase == "downloading":
                return lang.tr("Downloading version") + f" {target}", f"{st.get('progress', 0)} %", TEXT, \
                    int(st.get("progress", 0))
            if phase == "installing":
                return lang.tr("Installing version") + f" {target}", "Please wait, this takes a minute.", TEXT, 100
            return "Restarting ...", "The scoreboard comes back by itself.", TEXT, 100
        if asked and what == "install" and st.get("started", 0) < self.sw_asked:
            return "Starting the update ...", "", DIM, None
        if asked and what == "check" and st.get("checked", 0) < self.sw_asked:
            return "Checking for updates ...", "", DIM, None
        if time.time() - st.get("finished", 0) < 600 and phase in ("done", "failed") and st.get("message"):
            return st["message"], st.get("detail") or "", GREEN if phase == "done" else RED, None
        if st.get("available"):
            notes = st.get("notes") or "The scoreboard restarts once (about 20 seconds)."
            return lang.tr("Version") + f" {latest} " + lang.tr("is ready"), notes, GREEN, None
        if st.get("needs_image"):
            return lang.tr("Version") + f" {latest} " + lang.tr("needs a newer SD card image"), \
                "Flash the newest image from GitHub to get it.", AMBER, None
        if st.get("error"):
            return "Could not check for updates", st["error"], AMBER, None
        if st.get("note"):
            return st["note"], "", DIM, None
        if st.get("checked") and latest:
            return "Up to date", "", GREEN, None
        return "Not checked yet", "", DIM, None

    def draw_software(self) -> None:
        """Settings > Software: the board software's version, and updating it."""
        c = self.canvas
        st = system.update_state()
        self.screen_title("Board software", self.software_back)
        r = pygame.Rect(16, 84, W - 32, H - 100)
        draw_card(c, r, 22)
        x = r.x + 32
        text(c, "Installed", 28, DIM, (x, r.y + 24))
        text(c, VERSION, 110, TEXT, (x - 4, r.y + 54), weight="bold")
        image = st.get("image") or ""
        text(c, (lang.tr("SD card image") + f" {image}") if image else "", 28, DIM, (x, r.y + 150))

        head, detail, color, progress = self.software_status(st)
        y = r.y + 214
        text(c, head, 44, color, (x, y), "topleft", r.w - 64, weight="semibold")
        if detail:
            text(c, detail if len(detail) <= 90 else detail[:88] + "...", 30, DIM, (x, y + 52), "topleft", r.w - 64)
        if progress is not None:
            bar = pygame.Rect(x, y + 100, r.w - 64, 12)
            round_rect(c, KEY_DARK, bar, 6)
            if progress > 0:
                round_rect(c, SELECT, pygame.Rect(bar.x, bar.y, max(12, bar.w * progress // 100), bar.h), 6)

        by = r.bottom - 88
        if st.get("checked"):
            when = time.strftime("%H:%M" if time.time() - st["checked"] < 86400 else "%d.%m. %H:%M",
                               time.localtime(st["checked"]))
            text(c, lang.tr("Last checked") + f" {when}", 26, DIM, (x, by - 34))
        busy = self.software_working(st) or (steady.now() - getattr(self, "sw_asked", 0.0) < 20)
        self.add_button((x, by, 300, 64), "Check now", (lambda: None) if busy else self.software_do("check"))
        if st.get("available") and not busy:
            sure = self.confirm == "update"
            label = "Tap again to update" if sure else lang.tr("Update to") + f" {st.get('latest')}"
            self.add_button((r.right - 32 - 420, by, 420, 64), label, self.tap_twice("update", self.software_do("install")),
                            PRIMARY, PRIMARY_ON)

    def power(self, action: str, msg: str) -> Callable[[], None]:
        def run() -> None:
            self.power_msg = msg
            self.dirty = True

            def go() -> None:  # not via system.run: a Wi-Fi scan or time check running must not hold it up
                msg_, ok = system.power(action)
                if not ok:  # refused: back to Settings, with the reason
                    self.power_msg = ""
                    self.toast(msg_, False)
            threading.Thread(target=go, name="power", daemon=True).start()
        return run

    def open_wifi(self) -> None:
        self.confirm = ""
        self.view = "wifi"
        system.run(system.scan, "scan")

    def pick_network(self, n: dict) -> Callable[[], None]:
        def run() -> None:
            if n["active"] or system.status.busy:
                return
            if n["known"] or not n["secure"]:
                system.run(lambda: system.connect(n["ssid"]), "connect")
            else:
                self.kb = {"text": "", "index": None, "shift": False, "purpose": "wifi", "sym": False,
                           "ssid": n["ssid"]}
                self.view = "keyboard"
        return run

    def draw_wifi(self) -> None:
        c, st = self.canvas, system.status
        self.screen_title("Wi-Fi networks", lambda: setattr(self, "view", "settings"))
        busy = {"scan": "Searching ...", "connect": "Connecting ...", "disconnect": "Disconnecting ..."}.get(st.busy)
        self.add_button((W - 236, 12, 220, 56), busy or "Refresh",
                        (lambda: None) if busy else (lambda: system.run(system.scan, "scan")), size=32)
        if st.wifi_error and not st.networks:
            text(c, st.wifi_error, 40, DIM, (W // 2, H // 2), "center", W - 80)
            return
        if not st.networks:
            text(c, "Searching ..." if st.busy else "No networks found", 40, DIM, (W // 2, H // 2), "center")
            return
        for i, n in enumerate(st.networks[:6]):
            r = pygame.Rect(16, 84 + i * 84, W - 32, 72)
            b = Button(r, "", self.pick_network(n), color=_mix(PANEL, SELECT, 0.2) if n["active"] else PANEL)
            self.buttons.append(b)
            round_rect(c, BTN_DOWN if self.is_pressed(b) else b.color, r, 16)
            network_icon(c, (r.x + 40, r.centery - 2), ("wifi", n["signal"]), b.color)
            text(c, n["ssid"], 36, TEXT, (r.x + 84, r.centery), "midleft", W - 420)
            tag = "Connected" if n["active"] else "Saved" if n["known"] else ""
            if tag:
                text(c, tag, 28, GREEN if n["active"] else DIM, (r.right - 70, r.centery), "midright")
            if n["secure"]:
                lock_icon(c, (r.right - 36, r.centery))

    # Sign-in with a device code: a QR for the phone plus the code
    def draw_login(self, login: dict, signed_out: bool = False) -> None:
        """Sign-in with the phone: QR code on the left, the steps and the code on the right."""
        c = self.canvas
        title = "Signed out by Autodarts - please sign in again" if signed_out else "Sign in to Autodarts"
        self.back_button(self.hide_login)
        text(c, title, 40, AMBER if signed_out else TEXT, (W // 2, 40), "center", W - 2 * 190, weight="bold")
        qr_box = pygame.Rect(16, 72, 420, 512)
        round_rect(c, (255, 255, 255), qr_box, 22)
        qr = self.qr_surface(login.get("link", ""), 372)
        if qr:
            c.blit(qr, qr.get_rect(midtop=(qr_box.centerx, qr_box.y + 24)))
        text(c, "Scan with your phone", 32, (22, 24, 28), (qr_box.centerx, qr_box.bottom - 70), "center", weight="semibold")
        text(c, lang.tr("Code") + f"  {login.get('code', '')}", 26, (90, 96, 110), (qr_box.centerx, qr_box.bottom - 34),
             "center", qr_box.w - 40)

        # or type the account in: two fields, each opens the keyboard
        card = pygame.Rect(452, 72, W - 452 - 16, 512)
        draw_card(c, card, 22)
        x, fw = card.x + 32, card.w - 64
        text(c, "Or sign in here", 34, TEXT, (x, card.y + 28))
        busy = self.shared.login_busy
        fields = (("Username or email", self.login_user, self.open_account_login, card.y + 96),
                  ("Password", "", self.open_password_login, card.y + 236))
        for label, value, act, y in fields:
            text(c, label, 26, DIM, (x, y))
            f = Button((x, y + 34, fw, 80), "", act if not busy else (lambda: None))
            self.buttons.append(f)
            round_rect(c, BTN_DOWN if self.is_pressed(f) else BG, f.rect, 16)
            round_rect(c, OUTLINE, f.rect, 16, width=2)
            text(c, value or ("Tap to type" if label != "Password" else "••••••••"), 36,
                 TEXT if value else FAINT, (f.rect.x + 22, f.rect.centery + 1), "midleft", fw - 44)
        if busy:
            text(c, "Signing in ...", 36, AMBER, (card.centerx, card.bottom - 60), "center")
        else:
            text(c, "The password is not stored", 24, FAINT, (card.centerx, card.bottom - 52), "center")

    def qr_surface(self, data: str, size: int) -> Optional[pygame.Surface]:
        if not data:
            return None
        if data not in self.qr_cache:
            try:
                import segno
            except ImportError:
                return None
            matrix = list(segno.make(data, error="m").matrix)
            n = len(matrix)
            img = pygame.Surface((n, n))
            img.fill((255, 255, 255))
            for y, row in enumerate(matrix):
                for x, v in enumerate(row):
                    if v:
                        img.set_at((x, y), (0, 0, 0))
            self.qr_cache[data] = pygame.transform.scale(img, (size, size))
        return self.qr_cache[data]

    # The match: one row per player; the thrower's row is big (layout "Rows")
    @staticmethod
    def row_heights(n: int, active: Optional[int]) -> List[int]:
        avail = H - 2 * EDGE
        if n <= 1:
            return [avail]
        big_h = 300 if n == 2 else 324 if n <= 4 else 294
        if active is None:
            return [(avail - ROW_GAP * (n - 1)) // n] * n
        small_h = (avail - big_h - ROW_GAP * (n - 1)) // (n - 1)
        return [big_h if i == active else small_h for i in range(n)]

    def draw_match(self, v: MatchView, status: str, now: float) -> None:
        c = self.canvas
        if self.fix is not None and not v.winner:
            self.draw_fix(v)  # the correction fills the screen
            return
        active = next((i for i, p in enumerate(v.players) if p.active), None)
        y = EDGE
        for i, (p, h) in enumerate(zip(v.players, self.row_heights(len(v.players), active))):
            r = pygame.Rect(EDGE, y, W - 2 * EDGE, h)
            if p.active:
                self.draw_active_row(r, p, v)
            else:
                self.draw_row(r, p)
            y += h + ROW_GAP

        if status != "online":  # always visible: the link to Autodarts is down
            pygame.draw.circle(c, RED if status == "offline" else AMBER, (W - 14, 14), 8)
        if now < self.controls_until:
            self.draw_controls(v, status)
        if v.winner:
            self.draw_winner(v.winner)

    def draw_row(self, r: pygame.Rect, p) -> None:
        c = self.canvas
        draw_card(c, r, 16)
        c.set_clip(r)  # nothing of this card may spill into the next one
        info = f"Legs {p.legs}" + (f" · Sets {p.sets}" if p.sets else "")
        name_w = W - 560 - 40  # left of the score
        info_size, gap = 30, 2
        info_h = font(info_size).get_height()
        name_size = min(96, int((r.h - info_h - gap - 10) / 0.75))  # font height is ~0.75 of its size here
        if name_size >= 44:
            # badge, a big name and the info line under it, centred in the card together
            block = font(name_size).get_height() + gap + info_h
            top = r.centery - block // 2
            x = r.x + 24
            nr = text(c, p.name, name_size, DIM, (x, top), max_w=name_w - (x - r.x), weight="semibold")
            text(c, info, info_size, FAINT, (x + 2, nr.bottom + gap), max_w=name_w - (x - r.x))
        else:
            # a slim card: the name as big as the card allows; the info only if there is room beside it
            x = r.x + 20
            nr = text(c, p.name, int(r.h * 0.95), DIM, (x, r.centery + 2), "midleft", name_w - (x - r.x), weight="semibold")
            room = name_w - (nr.right - r.x) - 24
            if room > 120:
                text(c, info, max(20, int(r.h * 0.4)), FAINT, (nr.right + 24, r.centery + 2), "midleft", room)
        img = big_number(p.score, W - 560, r.h - 12, SCORE_DIM)
        c.blit(img, img.get_rect(midright=(r.right - 14, r.centery)))
        c.set_clip(None)

    def draw_active_row(self, r: pygame.Rect, p, v: MatchView) -> None:
        c = self.canvas
        takeout = self.takeout and not v.busted and not v.winner
        round_rect(c, BUST_BG if v.busted else TAKEOUT_BG if takeout else PANEL_ACTIVE, r, 18)
        round_rect(c, RED if v.busted else TAKEOUT_EDGE if takeout else EDGE_ACTIVE, r, 18, width=3)
        img = big_number(p.score, W - 470, r.h - 14, ACTIVE_DIGITS)
        c.blit(img, img.get_rect(midright=(r.right - 14, r.centery)))

        x = r.x + 22
        size = 80 if r.h >= 280 else 64
        nr = text(c, p.name, size, ON_DARK, (x, r.y + 10), max_w=440, weight="bold")
        info = f"Legs {p.legs}" + (f" · Sets {p.sets}" if p.sets else "")
        ir = text(c, info, 32, (255, 214, 170) if takeout else ACTIVE_SUB, (x + 2, nr.bottom + 6), max_w=430)

        # a coloured label: BUST, bull-off or the checkout
        label, fg, bg, size = None, None, None, 50
        if v.busted:
            label, fg, bg, size = "BUST", ON_DARK, RED, 60
        elif takeout:
            label, fg, bg, size = "Remove darts", (60, 28, 0), TAKEOUT_EDGE, 54
        elif v.bull_off:
            label, fg, bg = "Bull-off", CHECKOUT, (58, 46, 8)
        elif v.checkout:
            label, fg, bg = v.checkout, CHECKOUT, (58, 46, 8)
        if label:
            f = font(size)
            lw = min(440, f.size(lang.tr(label))[0] + 36)
            pill = pygame.Rect(x, ir.bottom + 12, lw, f.get_height() + 8)
            round_rect(c, bg, pill, 14)
            text(c, label, size, fg, (pill.x + 18, pill.centery + 2), "midleft", lw - 30, weight="bold")

        # this visit's darts along the bottom of the card
        bw, bh, g = 120, 72, 10
        by = r.bottom - bh - 14
        for i in range(3):
            box = pygame.Rect(x + i * (bw + g), by, bw, bh)
            round_rect(c, BUST_BOX if v.busted else (100, 46, 0) if takeout else DART_BOX, box, 16)
            if self.fix is not None and self.fix["index"] == i:
                round_rect(c, EDGE_ACTIVE, box, 16, width=3)
            if not v.winner and i <= len(v.darts):  # a dart, or the next one: tap to correct it
                self.buttons.append(Button(box.inflate(8, 16), "", self.open_fix(i, v.darts)))
            has = i < len(v.darts)
            label = v.darts[i] if has else "-"
            color = (BRIGHT_RED if label == "Miss" else ON_DARK) if has else ACTIVE_SUB
            text(c, label, 46, color, box.center, "center", bw - 10, weight="semibold")

    def draw_controls(self, v: MatchView, status: str) -> None:
        """The match buttons along the bottom; shown for a few seconds after a tap on the scoreboard."""
        c = self.canvas
        h = 84
        panel = pygame.Surface((W, h + 16), pygame.SRCALPHA)
        panel.fill((8, 10, 14, 235))
        c.blit(panel, (0, H - h - 16))
        g = 12
        bw = (W - 24 - 4 * g) // 5
        sure = self.confirm == "endmatch"

        def end_now() -> None:
            self.confirm_end = True  # end_match's own second-tap check is already done here
            self.end_match()
        for i, (label, act, color) in enumerate((
                ("Undo", self.undo, BTN), ("Next player", self.next_player, BTN),
                ("Reset board", self.reset_board, (196, 116, 18)), ("Calibrate", self.calibrate_board, (104, 62, 186)),
                ("Tap again" if sure else "End match", self.tap_twice("endmatch", end_now), RED if sure else (170, 40, 60)))):
            b = Button((12 + i * (bw + g), H - h - 8, bw, h), label, self.keep_controls(act), color=color, size=34)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))

    # --- dart correction --------------------------------------------------------------------------
    def open_fix(self, i: int, darts: List[str]) -> Callable[[], None]:
        def run() -> None:
            label = darts[i] if i < len(darts) else ""
            num = segments.parse(field_name(label) or "Miss")[0]
            start = segments.ORDER.index(num) if num in segments.ORDER else 0  # the wheel starts on its number
            self.fix = {"index": i, "was": label, "pos": float(start), "target": None, "grab": None}
            self.controls_until = 0.0
        return run

    def fix_pick(self, label: str) -> Callable[[], None]:
        def run() -> None:
            f, self.fix = self.fix, None
            if f is None:
                return
            if self.demo:
                self.demo.correct(f["index"], label)
            elif self.link:
                self.link.correct_dart(f["index"], label)
        return run

    # the number wheel: follows the finger, spins on after a flick, always comes to rest on a number
    def wheel_number(self) -> int:
        f = self.fix
        return segments.ORDER[round(f["pos"] if f["target"] is None else f["target"]) % 20]

    def wheel_busy(self) -> bool:
        return self.fix is not None and (self.fix.get("grab") is not None or self.fix.get("target") is not None)

    def wheel_grab(self, p) -> None:
        f = self.fix
        if f is None:
            return
        # a touch stops a spinning wheel where it is
        f["grab"] = {"y": p[1], "pos": f["pos"], "trail": [(steady.now(), p[1])], "moved": False,
                     "stopped": f["target"] is not None}
        f["target"] = None

    def wheel_drag(self, p) -> None:
        g = self.fix and self.fix.get("grab")
        if not g:
            return
        g["moved"] = g["moved"] or abs(p[1] - g["y"]) > 12
        if g["moved"]:
            self.fix["pos"] = g["pos"] + (g["y"] - p[1]) / WHEEL_ROW
        now = steady.now()
        g["trail"] = [(t, y) for t, y in g["trail"] if now - t < 0.1] + [(now, p[1])]

    def wheel_release(self, p) -> None:
        f = self.fix
        g = f and f.get("grab")
        if not g:
            return
        f["grab"] = None
        f["t"] = steady.now()
        if not g["moved"]:  # a tap on a number above or below the middle turns it into the middle
            rows = 0 if g["stopped"] else round((p[1] - WHEEL.centery) / WHEEL_ROW)
            f["target"], f["rate"] = round(f["pos"]) + max(-3, min(3, rows)), 14.0
            return
        (t0, y0), (t1, y1) = g["trail"][0], (f["t"], p[1])
        speed = (y0 - y1) / WHEEL_ROW / (t1 - t0) if t1 - t0 > 0.01 else 0.0  # numbers per second
        throw = max(-10.0, min(10.0, speed * 0.3))
        # spins on at the speed of the finger and slows down; a slow drag just settles on the nearest number
        f["target"], f["rate"] = round(f["pos"] + throw), (1 / 0.3 if abs(throw) > 0.5 else 14.0)

    def wheel_step(self, now: float) -> bool:
        """Move a spinning wheel on; True while it moves."""
        f = self.fix
        if f is None or f.get("target") is None or f.get("grab") is not None:
            return False
        dt = max(0.0, min(0.1, now - f.get("t", now)))
        f["t"] = now
        d = f["target"] - f["pos"]
        if abs(d) < 0.02:
            f["pos"], f["target"] = float(f["target"] % 20), None
        else:
            f["pos"] += d * (1 - math.exp(-f["rate"] * dt))
        return True

    def draw_wheel(self, c: pygame.Surface, pos: float) -> None:
        """The numbers on a drum: the one in the middle big and bright, the others fading away."""
        draw_card(c, WHEEL, 24)
        cy, cx = WHEEL.centery, WHEEL.centerx
        band = pygame.Rect(WHEEL.x + 10, cy - WHEEL_ROW // 2, WHEEL.w - 20, WHEEL_ROW)
        round_rect(c, _mix(PANEL, SELECT, 0.22), band, 18)
        round_rect(c, _mix(PANEL, SELECT, 0.6), band, 18, width=2)
        inner = WHEEL.inflate(-4, -4)
        base = math.floor(pos)
        old = c.get_clip()
        # above and below the middle: small and dim
        for area in (pygame.Rect(inner.x, inner.y, inner.w, band.y - inner.y),
                     pygame.Rect(inner.x, band.bottom, inner.w, inner.bottom - band.bottom)):
            c.set_clip(area)
            for k in range(base - 4, base + 6):
                d = abs(k - pos)
                if d < 3.0:  # fades out before the edge of the card
                    text(c, str(segments.ORDER[k % 20]), 64, _mix(DIM, PANEL, min(1.0, (d / 3.0) ** 1.8)),
                         (cx, round(cy + (k - pos) * WHEEL_ROW) + 2), "center", weight="semibold")
        # in the middle: big and bright (a number turning in grows as it crosses the edge)
        c.set_clip(band)
        for k in (base, base + 1):
            text(c, str(segments.ORDER[k % 20]), 92, TEXT, (cx, round(cy + (k - pos) * WHEEL_ROW) + 3), "center",
                 weight="bold")
        c.set_clip(old)

    def draw_fix(self, v: MatchView) -> None:
        """Correction: turn the wheel to the number, tap the field. 25, Bull and Miss as buttons."""
        c, f = self.canvas, self.fix
        paint_background(c)
        was = field_name(f.get("was") or "")
        num = self.wheel_number()

        self.draw_wheel(c, f["pos"])
        wheel = Button(WHEEL, "", lambda: None)
        wheel.wheel = True  # the event loop turns it with the finger
        self.buttons.append(wheel)

        x0 = WHEEL.right + 16
        rw = W - 16 - x0
        text(c, lang.tr("Dart") + f" {f['index'] + 1}", 60, TEXT, (x0 + 6, 46), "midleft", weight="bold")
        text(c, (lang.tr("Camera read") + f" {was}") if was else lang.tr("No dart yet"), 32, DIM, (x0 + 8, 88),
             "midleft", rw - 220)
        cancel = Button((W - 16 - 190, 20, 190, 76), "Cancel", self.close_fix, size=40)
        self.buttons.append(cancel)
        cancel.draw(c, self.is_pressed(cancel))

        def field(rect, label, title, points, color=None, text_color=None):
            b = Button(rect, "", self.fix_pick(label), color)
            self.buttons.append(b)
            b.draw(c, self.is_pressed(b))
            r = pygame.Rect(rect)
            if label == was:  # what the camera read: ringed in yellow
                round_rect(c, AMBER, r, 14, width=3)
            if points:
                text(c, title, 52, text_color or TEXT, (r.x + 28, r.centery + 1), "midleft", r.w - 150,
                     weight="semibold")
                text(c, points, 40, AMBER if label == was else DIM, (r.right - 26, r.centery + 1), "midright",
                     weight="semibold")
            else:
                text(c, title, 52, text_color or TEXT, r.center, "center", r.w - 24, weight="semibold")

        # Single / Double / Triple of the number on the wheel, with what they score
        for k, name in enumerate(("Single", "Double", "Triple")):
            field((x0, 112 + k * 116, rw, 104), f"{'SDT'[k]}{num}", f"{lang.tr(name)} {num}", str(num * (k + 1)))
        # the bulls and Miss along the bottom
        bw = (rw - 24) // 3
        for k, (label, color, tc) in enumerate((("25", None, None), ("Bull", None, None),
                                                ("Miss", BUST_BOX, BRIGHT_RED))):
            field((x0 + k * (bw + 12), 460, bw if k < 2 else rw - 2 * (bw + 12), 124), label, lang.tr(label), "",
                  color, tc)

    def close_fix(self) -> None:
        self.fix = None

    def keep_controls(self, act: Callable[[], None]) -> Callable[[], None]:
        def run() -> None:
            act()
            self.controls_until = steady.now() + CONTROLS_SHOW
        return run

    def draw_winner(self, name: str) -> None:
        c = self.canvas
        r = pygame.Rect(80, 120, W - 160, 260)
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 150))
        c.blit(shade, (0, 0))
        round_rect(c, PANEL_ACTIVE, r, 24)
        round_rect(c, EDGE_ACTIVE, r, 24, width=4)
        text(c, "Game shot and the match", 40, BRIGHT_GREEN, (r.centerx, r.y + 60), "center", weight="semibold")
        text(c, name, 110, ON_DARK, (r.centerx, r.centery + 30), "center", r.w - 40, weight="bold")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--window", action="store_true")
    ap.add_argument("--snapshot")
    ap.add_argument("--after", type=float, default=3.0)
    ap.add_argument("--match", help="follow this match (its id or play.autodarts.io link)")
    ap.add_argument("--log", action="store_true", help="write every live message to live-log.txt")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    App(args).run()
    pygame.quit()


if __name__ == "__main__":
    main()
