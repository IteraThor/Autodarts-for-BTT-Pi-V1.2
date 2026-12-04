"""Checkout suggestions for X01 double-out, e.g. 121 -> T20 T11 D14 (fewest darts first)."""
from functools import lru_cache
from typing import List, Optional, Tuple

Dart = Tuple[str, int]  # (label, points)

# Finishing doubles in order of preference
_DOUBLE_ORDER = [20, 16, 18, 12, 10, 8, 19, 17, 14, 15, 13, 11, 9, 6, 4, 7, 5, 3, 2, 1]
_DOUBLES: List[Dart] = [(f"D{n}", 2 * n) for n in _DOUBLE_ORDER] + [("Bull", 50)]

# Set-up darts in order of preference: big trebles, then singles, the bulls, small trebles, doubles
_SETUP: List[Dart] = (
    [(f"T{n}", 3 * n) for n in range(20, 9, -1)]
    + [(str(n), n) for n in range(20, 0, -1)]
    + [("25", 25), ("Bull", 50)]
    + [(f"T{n}", 3 * n) for n in range(9, 0, -1)]
    + [(f"D{n}", 2 * n) for n in range(20, 0, -1)]
)


@lru_cache(maxsize=None)
def checkout(score: int, darts_left: int = 3) -> Optional[Tuple[str, ...]]:
    """The preferred way to finish score on a double with at most darts_left darts, or None."""
    if score < 2 or score > 170 or darts_left < 1:
        return None
    best: Optional[Tuple[int, Tuple[str, ...]]] = None

    def consider(cost: int, route: Tuple[str, ...]) -> None:
        nonlocal best
        if best is None or cost < best[0]:
            best = (cost, route)

    for d_rank, (d_label, d_pts) in enumerate(_DOUBLES):
        if d_pts == score:
            consider(d_rank, (d_label,))
    if best is None and darts_left >= 2:
        for s_rank, (s_label, s_pts) in enumerate(_SETUP):
            for d_rank, (d_label, d_pts) in enumerate(_DOUBLES):
                if s_pts + d_pts == score:
                    consider(100 + s_rank + d_rank, (s_label, d_label))
    if best is None and darts_left >= 3:
        for a_rank, (a_label, a_pts) in enumerate(_SETUP):
            for b_rank, (b_label, b_pts) in enumerate(_SETUP):
                rest = score - a_pts - b_pts
                for d_rank, (d_label, d_pts) in enumerate(_DOUBLES):
                    if d_pts == rest:
                        consider(200 + a_rank + b_rank + d_rank, (a_label, b_label, d_label))
    return best[1] if best else None
