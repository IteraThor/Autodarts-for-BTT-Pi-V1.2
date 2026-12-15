"""Dart labels (T20, D16, S5, 25, Bull, Miss) as Autodarts segments and board coordinates.

Autodarts places a dart by its coordinates: the board centre is (0, 0), the outer edge of the double
ring is radius 1 and 20 is straight up. A correction sends the middle of the wanted segment."""
import math
from typing import Dict, Tuple

# Clockwise from the top
ORDER = [20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5]

# Middle of each ring, as a share of the double ring's outer radius (170 mm on a standard board)
RADIUS = {1: 0.79, 2: 0.976, 3: 0.606}
BED = {1: "SingleOuter", 2: "Double", 3: "Triple"}


def parse(label: str) -> Tuple[int, int]:
    """(number, multiplier): T20 -> (20, 3), S5 or 5 -> (5, 1), 25 -> (25, 1), Bull -> (25, 2), Miss -> (0, 0)."""
    up = label.strip().upper()
    if up == "BULL":
        return 25, 2
    if up == "25":
        return 25, 1
    if up in ("MISS", ""):
        return 0, 0
    if up[0] in "SDT":
        return int(up[1:]), {"S": 1, "D": 2, "T": 3}[up[0]]
    return int(up), 1


def coords(label: str) -> Dict[str, float]:
    num, mult = parse(label)
    if num == 25:
        return {"x": 0.0, "y": 0.0 if mult == 2 else 0.065}
    if num == 0:
        return {"x": 0.0, "y": 1.2}  # off the board, above the 20
    a = math.radians(90 - 18 * ORDER.index(num))
    r = RADIUS[mult]
    return {"x": round(r * math.cos(a), 4), "y": round(r * math.sin(a), 4)}


def segment(label: str) -> Dict:
    """The segment object play.autodarts.io sends with a dart."""
    num, mult = parse(label)
    if num == 0:
        return {"name": "Miss", "number": 0, "bed": "Outside", "multiplier": 0}
    if num == 25:
        return {"name": "Bull" if mult == 2 else "25", "number": 25, "bed": "Double" if mult == 2 else "Single",
                "multiplier": mult}
    return {"name": "SDT"[mult - 1] + str(num), "number": num, "bed": BED[mult], "multiplier": mult}
