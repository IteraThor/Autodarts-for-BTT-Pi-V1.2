"""Renders the boot picture for the 1024x600 screen. Run on the PC:  python boot/make_splash.py

Writes (all in boot/):
  splash.bgr          raw 1024x600 BGR - the Pi framebuffer's own layout, shown by init.sh / splash.py
  splash-bar.bgr      the loading bar's area, completely filled (splash.py copies it in, left to right)
  splash-bar.txt      where that area is: x y w h, and the glow margin around the bar
  splash_preview.png  to look at (splash_preview_full.png: with the bar full)
Uses Pillow + numpy and the Windows font Bahnschrift; the logo is boot/iterathor.jpg.
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1024, 600
SS = 3                                   # shapes are drawn 3x larger, then shrunk: smooth edges
FONT = "C:/Windows/Fonts/bahnschrift.ttf"

# colours: the logo's navy and steel blue, plus an electric blue accent
NAVY_DEEP = (4, 8, 19)
NAVY = (18, 33, 68)
SEG_DARK = (9, 17, 36)
SEG_LIGHT = (23, 39, 76)
RING_A = (38, 108, 238)                  # doubles/trebles on the dark segments
RING_B = (128, 164, 205)                 # ... on the light segments (the logo's steel blue)
CYAN = (96, 214, 255)                    # the bright end of the loading bar
NUMBER_RING = (7, 13, 28)
WIRE = (120, 152, 205)
STEEL = (122, 155, 190)
WHITE = (240, 245, 255)

# dartboard: centre, radii (proportions of a real board, double ring outer edge = DOUBLE)
CX, CY = 800, 300
DOUBLE = 212
R_DOUBLE_IN = DOUBLE * 162 / 170
R_TREBLE_OUT = DOUBLE * 107 / 170
R_TREBLE_IN = DOUBLE * 99 / 170
R_BULL = DOUBLE * 15.9 / 170
R_EYE = DOUBLE * 6.35 / 170
R_EDGE = 274
NUMBERS = [20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5]

# left column: logo, title, by-line, loading bar
COL_X = 76
LOGO_H, LOGO_Y = 176, 92
TITLE_Y = 304
BAR = (COL_X, 482, 360, 6)               # the bar itself: x, y, w, h
BAR_PAD = 20                             # glow around it, part of the copied area


def font(size, style):
    f = ImageFont.truetype(FONT, size)
    f.set_variation_by_name(style)
    return f


def radial(cx, cy, r, inner, outer, power=1.0):
    """Float RGB image: inner colour at (cx, cy) fading to outer at distance r."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    t = np.clip(np.hypot(x - cx, y - cy) / r, 0, 1) ** power
    return np.array(inner, np.float32) * (1 - t)[..., None] + np.array(outer, np.float32) * t[..., None]


def over(base, layer):
    """Alpha-composite an RGBA PIL layer (W x H) onto the float RGB array."""
    a = np.asarray(layer, np.float32)
    alpha = a[..., 3:4] / 255.0
    return base * (1 - alpha) + a[..., :3] * alpha


def add(base, layer, strength):
    """Add a glow (RGBA PIL layer, premultiplied by its alpha) onto the float RGB array."""
    a = np.asarray(layer, np.float32)
    return base + a[..., :3] * (a[..., 3:4] / 255.0) * strength


def shrink(img):
    return img.resize((W, H), Image.LANCZOS)


def sector(d, r0, r1, a0, a1, fill):
    """Ring piece between radii r0..r1 and angles a0..a1 (degrees, 0 = right, clockwise), at SS scale."""
    steps = max(6, int(abs(a1 - a0) * 1.5))
    pts = []
    for i in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        pts.append(((CX + r1 * math.cos(a)) * SS, (CY + r1 * math.sin(a)) * SS))
    for i in range(steps, -1, -1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        pts.append(((CX + r0 * math.cos(a)) * SS, (CY + r0 * math.sin(a)) * SS))
    d.polygon(pts, fill=fill)


def circle(d, r, **kw):
    d.ellipse(((CX - r) * SS, (CY - r) * SS, (CX + r) * SS, (CY + r) * SS), **kw)


def board_layers():
    board = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d, g = ImageDraw.Draw(board), ImageDraw.Draw(glow)
    circle(d, R_EDGE, fill=NUMBER_RING + (255,))
    for i, _n in enumerate(NUMBERS):
        mid = -90 + i * 18
        a0, a1 = mid - 9, mid + 9
        seg = SEG_DARK if i % 2 == 0 else SEG_LIGHT
        ring = RING_A if i % 2 == 0 else RING_B
        sector(d, R_BULL, R_TREBLE_IN, a0, a1, seg + (255,))
        sector(d, R_TREBLE_OUT, R_DOUBLE_IN, a0, a1, seg + (255,))
        sector(d, R_TREBLE_IN, R_TREBLE_OUT, a0, a1, ring + (255,))
        sector(d, R_DOUBLE_IN, DOUBLE, a0, a1, ring + (255,))
        sector(g, R_TREBLE_IN, R_TREBLE_OUT, a0, a1, ring + (150,))
        sector(g, R_DOUBLE_IN, DOUBLE, a0, a1, ring + (150,))
    circle(d, R_BULL, fill=RING_A + (255,))
    circle(d, R_EYE, fill=WHITE + (255,))
    circle(g, R_BULL, fill=RING_A + (200,))
    circle(g, R_EYE, fill=WHITE + (255,))
    # wires: thin and light, drawn on top
    wire = WIRE + (110,)
    for i in range(20):
        a = math.radians(-90 + i * 18 - 9)
        d.line(((CX + R_BULL * math.cos(a)) * SS, (CY + R_BULL * math.sin(a)) * SS,
                (CX + DOUBLE * math.cos(a)) * SS, (CY + DOUBLE * math.sin(a)) * SS), fill=wire, width=SS)
    for r in (R_EYE, R_BULL, R_TREBLE_IN, R_TREBLE_OUT, R_DOUBLE_IN, DOUBLE):
        circle(d, r, outline=wire, width=SS)
    # rim of the board
    circle(d, R_EDGE, outline=(70, 120, 210, 255), width=2 * SS)
    circle(g, R_EDGE, outline=(70, 130, 255, 255), width=3 * SS)
    return shrink(board), shrink(glow)


def logo_cutout(height):
    """The logo without its square background: everything outside its white outline is removed."""
    src = Image.open(os.path.join(HERE, "iterathor.jpg")).convert("RGB")
    lum = src.convert("L").point(lambda v: 255 if v > 140 else 0)
    for corner in ((0, 0), (src.width - 1, 0), (0, src.height - 1), (src.width - 1, src.height - 1)):
        if lum.getpixel(corner) == 0:
            ImageDraw.floodfill(lum, corner, 128)
    mask = lum.point(lambda v: 0 if v == 128 else 255)
    box = mask.getbbox()
    rgba = src.crop(box)
    rgba.putalpha(mask.crop(box))
    w = round(rgba.width * height / rgba.height)
    return rgba.resize((w, height), Image.LANCZOS)


def text_tracked(d, xy, s, f, fill, tracking=0.0):
    x, y = xy
    for ch in s:
        d.text((x, y), ch, font=f, fill=fill)
        x += f.getlength(ch) + tracking
    return x


def main():
    # background: deep navy, lighter behind the board and faintly behind the logo
    img = radial(CX, CY, 760, NAVY, NAVY_DEEP, 0.9)
    img += radial(COL_X + 80, 170, 330, (14, 26, 56), (0, 0, 0), 1.4)

    # faint rings around the board, reaching into the left side
    deco = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    for r, a in ((318, 34), (378, 24), (452, 17), (540, 12), (642, 8)):
        circle(dd, r, outline=(90, 140, 230, a), width=SS)
    for k in range(0, 360, 6):  # tick marks on the first ring
        t = math.radians(k)
        r0, r1 = (318, 330) if k % 18 == 0 else (318, 323)
        dd.line(((CX + r0 * math.cos(t)) * SS, (CY + r0 * math.sin(t)) * SS,
                 (CX + r1 * math.cos(t)) * SS, (CY + r1 * math.sin(t)) * SS), fill=(110, 160, 245, 40), width=SS)
    img = over(img, shrink(deco))

    # the board, its glow and a soft halo around it
    board, glow = board_layers()
    halo = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((CX - R_EDGE, CY - R_EDGE, CX + R_EDGE, CY + R_EDGE), fill=(40, 100, 255, 120))
    img = add(img, halo.filter(ImageFilter.GaussianBlur(38)), 0.55)
    img = over(img, board)
    img = add(img, glow.filter(ImageFilter.GaussianBlur(7)), 0.9)
    img = add(img, glow.filter(ImageFilter.GaussianBlur(2)), 0.35)

    # glassy sheen over the top left of the board
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    inside = np.clip(R_EDGE - np.hypot(x - CX, y - CY), 0, 1)
    sheen = np.clip(1 - np.hypot(x - (CX - 120), (y - (CY - 150)) * 1.25) / 300, 0, 1) ** 2 * 0.10 * inside
    img = img * (1 - sheen[..., None]) + np.array(WHITE, np.float32) * sheen[..., None]

    # numbers around the board
    numbers = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    nd = ImageDraw.Draw(numbers)
    nf = font(23, "SemiBold")
    for i, n in enumerate(NUMBERS):
        a = math.radians(-90 + i * 18)
        r = (DOUBLE + R_EDGE) / 2 + 1
        nd.text((CX + r * math.cos(a), CY + r * math.sin(a)), str(n), font=nf, fill=(150, 176, 215, 255), anchor="mm")
    img = add(img, numbers.filter(ImageFilter.GaussianBlur(3)), 0.5)
    img = over(img, numbers)

    # logo with a blue glow behind it
    logo = logo_cutout(LOGO_H)
    lx, ly = COL_X - 4, LOGO_Y
    lg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", logo.size, (50, 120, 255, 255))
    shadow.putalpha(logo.getchannel("A"))
    lg.paste(shadow, (lx, ly), shadow)
    img = add(img, lg.filter(ImageFilter.GaussianBlur(16)), 0.55)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(logo, (lx, ly), logo)
    img = over(img, layer)

    # title and by-line
    text = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(text)
    tf = font(50, "Bold")
    xf = font(37, "Light")
    ty = TITLE_Y
    x = text_tracked(td, (COL_X, ty), "BTT", tf, WHITE + (255,), 1.0)
    x = text_tracked(td, (x + 8, ty + 8), "\u00d7", xf, (90, 170, 255, 255))
    text_tracked(td, (x + 9, ty), "AUTODARTS", tf, WHITE + (255,), 1.0)
    # accent line: bright to transparent
    for i in range(64):
        td.line(((COL_X + i, ty + 70), (COL_X + i, ty + 72)), fill=(70, 150, 255, int(255 * (1 - i / 64) ** 1.2)))
    bx = text_tracked(td, (COL_X, ty + 86), "by ", font(25, "Light"), (130, 150, 185, 255), 0.6)
    text_tracked(td, (bx, ty + 86), "IteraThor", font(25, "SemiBold"), STEEL + (255,), 0.8)
    img = add(img, text.filter(ImageFilter.GaussianBlur(10)), 0.22)
    img = over(img, text)

    # loading bar: rounded track; the filled version is written separately for splash.py
    bx0, by0, bw, bh = BAR
    track = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    ImageDraw.Draw(track).rounded_rectangle((bx0 * SS, by0 * SS, (bx0 + bw) * SS, (by0 + bh) * SS),
                                            radius=bh * SS // 2, fill=(26, 42, 80, 255))
    empty = over(img.copy(), shrink(track))

    fill = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fill)
    fd.rounded_rectangle((bx0 * SS, by0 * SS, (bx0 + bw) * SS, (by0 + bh) * SS), radius=bh * SS // 2,
                         fill=(255, 255, 255, 255))
    fill = shrink(fill)
    grad = np.zeros((H, W, 4), np.uint8)
    t = np.clip((np.arange(W) - bx0) / bw, 0, 1)
    for c in range(3):
        grad[..., c] = (np.array(RING_A)[c] * (1 - t) + np.array(CYAN)[c] * t).astype(np.uint8)
    grad[..., 3] = np.asarray(fill)[..., 3]
    bar_layer = Image.fromarray(grad, "RGBA")
    full = add(empty.copy(), bar_layer.filter(ImageFilter.GaussianBlur(6)), 0.9)
    full = over(full, bar_layer)

    def to8(a):  # light dither against banding in the dark gradients
        rng = np.random.default_rng(7)
        return np.clip(a + rng.uniform(-0.5, 0.5, a.shape), 0, 255).round().astype(np.uint8)

    empty8, full8 = to8(empty), to8(full)
    Image.fromarray(empty8, "RGB").save(os.path.join(HERE, "splash_preview.png"))
    Image.fromarray(full8, "RGB").save(os.path.join(HERE, "splash_preview_full.png"))
    with open(os.path.join(HERE, "splash.bgr"), "wb") as f:
        f.write(np.ascontiguousarray(empty8[..., ::-1]).tobytes())
    ax, ay = bx0 - BAR_PAD, by0 - BAR_PAD
    aw, ah = bw + 2 * BAR_PAD, bh + 2 * BAR_PAD
    with open(os.path.join(HERE, "splash-bar.bgr"), "wb") as f:
        f.write(np.ascontiguousarray(full8[ay:ay + ah, ax:ax + aw, ::-1]).tobytes())
    with open(os.path.join(HERE, "splash-bar.txt"), "w") as f:
        f.write(f"{ax} {ay} {aw} {ah} {BAR_PAD}\n")
    print("written splash.bgr", os.path.getsize(os.path.join(HERE, "splash.bgr")), "bytes, bar area",
          ax, ay, aw, ah)


if __name__ == "__main__":
    main()
