"""A simulated X01 match in Autodarts' state format, to try the scoreboard without a board."""
import copy
import random
import time
from typing import List, Optional, Tuple

from sb import clock
from sb.checkout import checkout

DART_EVERY = 1.3      # seconds between darts
TAKEOUT_PAUSE = 2.5   # seconds after a visit before the next player
RESTART_AFTER = 10.0  # seconds the winner is shown before a new match


def _parse(label: str) -> Tuple[str, int, int]:
    """(name, number, multiplier) of a target label like T20, D16, 5, 25, Bull."""
    if label == "Bull":
        return "Bull", 25, 2
    if label == "25":
        return "25", 25, 1
    if label[0] in "TD":
        return label, int(label[1:]), 3 if label[0] == "T" else 2
    return f"S{label}", int(label), 1


_NEIGHBOURS = {20: (1, 5), 19: (7, 3), 18: (4, 1), 17: (2, 3), 16: (8, 7), 15: (10, 2), 14: (9, 11),
               13: (6, 4), 12: (5, 9), 11: (14, 8), 10: (6, 15), 9: (12, 14), 8: (11, 16), 7: (16, 19),
               6: (13, 10), 5: (20, 12), 4: (18, 13), 3: (17, 19), 2: (15, 17), 1: (18, 20), 25: (20, 3)}


class DemoMatch:
    def __init__(self, names: Optional[List[str]] = None, base: int = 501, legs_to_win: int = 2):
        self.names = names or ["You", "Guest"]
        self.base = base
        self.legs_to_win = legs_to_win
        self.version = 0
        self._new_match()

    # --- match flow -------------------------------------------------------------------------
    def _new_match(self) -> None:
        n = len(self.names)
        self.legs = [0] * n
        self.leg = 1
        self.starter = 0
        self.points_total = [0] * n
        self.darts_total = [0] * n
        self.finished = False
        self.winner: Optional[int] = None
        self.history: List[dict] = []
        self._new_leg()

    def _new_leg(self) -> None:
        self.scores = [self.base] * len(self.names)
        self.player = self.starter
        self.round = 1
        self._new_visit()

    def _new_visit(self) -> None:
        self.throws: List[dict] = []
        self.visit_start = self.scores[self.player]
        self.busted = False
        self.next_at = clock.now() + DART_EVERY
        self.visit_over = False

    def _snapshot(self) -> None:
        keep = {k: copy.deepcopy(v) for k, v in self.__dict__.items() if k not in ("history", "names")}
        self.history.append(keep)
        del self.history[:-50]

    def tick(self, now: float) -> bool:
        """Advance the simulation; True when the state changed."""
        if now < self.next_at:
            return False
        if self.finished:
            self._new_match()
        elif self.visit_over:
            self._end_visit()
        else:
            self._throw()
        self.version += 1
        return True

    def _aim(self) -> str:
        rem = self.scores[self.player]
        route = checkout(rem, 3 - len(self.throws))
        if route:
            return route[0]
        return "T20" if rem > 60 else "T19" if rem > 40 else str(min(20, max(1, rem - 32)))

    def _throw(self) -> None:
        self._snapshot()
        name, num, mult = _parse(self._aim())
        r = random.random()
        if r < 0.30:
            pass  # hit what was aimed at
        elif r < 0.65 and mult != 1:
            mult = 1  # the single of the same number
        elif r < 0.90:
            num = random.choice(_NEIGHBOURS.get(num, (num,)))
            mult = 1 if num != 25 else 1
        else:
            num, mult = 0, 0
        pts = num * mult
        label = "Miss" if mult == 0 else ("Bull" if num == 25 and mult == 2 else "25" if num == 25 else
                                          {1: "S", 2: "D", 3: "T"}[mult] + str(num))
        self.throws.append({"segment": {"name": label, "number": num, "multiplier": mult}, "points": pts})
        self.darts_total[self.player] += 1
        left = self.scores[self.player] - pts
        if left < 0 or left == 1 or (left == 0 and mult != 2):
            self.busted = True
            self.scores[self.player] = self.visit_start
            self.visit_over = True
        else:
            self.scores[self.player] = left
            self.points_total[self.player] += pts
            if left == 0:
                self.legs[self.player] += 1
                self.visit_over = True
            elif len(self.throws) == 3:
                self.visit_over = True
        self.next_at = clock.now() + (TAKEOUT_PAUSE if self.visit_over else DART_EVERY)

    def _end_visit(self) -> None:
        if self.scores[self.player] == 0:
            if self.legs[self.player] >= self.legs_to_win:
                self.finished = True
                self.winner = self.player
                self.next_at = clock.now() + RESTART_AFTER
                return
            self.leg += 1
            self.starter = (self.starter + 1) % len(self.names)
            self._new_leg()
            return
        self.player = (self.player + 1) % len(self.names)
        if self.player == self.starter:
            self.round += 1
        self._new_visit()

    # --- controls -----------------------------------------------------------------------------
    def undo(self) -> bool:
        if not self.history:
            return False
        self.__dict__.update(self.history.pop())
        self.next_at = clock.now() + DART_EVERY * 2
        self.version += 1
        return True

    def next_player(self) -> None:
        if not self.finished:
            self._snapshot()
            self._end_visit()
            self.version += 1

    def correct(self, index: int, label: str) -> None:
        """Dart index of this visit becomes label; the visit's score is worked out again."""
        from .segments import parse, segment
        self._snapshot()
        num, mult = parse(label)
        t = {"segment": dict(segment(label)), "points": num * mult}
        if index < len(self.throws):
            self.throws[index] = t
        elif len(self.throws) < 3:
            self.throws.append(t)
        left, self.busted = self.visit_start, False
        for th in self.throws:
            left -= th["points"]
            if left < 0 or left == 1 or (left == 0 and th["segment"]["multiplier"] != 2):
                self.busted = True
                break
        self.scores[self.player] = self.visit_start if self.busted else left
        self.next_at = clock.now() + TAKEOUT_PAUSE * 2
        self.version += 1

    def reset_board(self) -> None:
        self.next_at = clock.now() + DART_EVERY
        self.version += 1

    # --- Autodarts-shaped state ---------------------------------------------------------------
    def state(self) -> dict:
        stats = []
        for i in range(len(self.names)):
            avg = self.points_total[i] / self.darts_total[i] * 3 if self.darts_total[i] else 0
            stats.append({"matchStats": {"average": avg}})
        return {
            "id": "demo",
            "variant": "X01",
            "settings": {"baseScore": self.base, "inMode": "Straight", "outMode": "Double"},
            "players": [{"name": n} for n in self.names],
            "gameScores": list(self.scores),
            "scores": [{"legs": l, "sets": 0} for l in self.legs],
            "stats": stats,
            "player": self.player,
            "leg": self.leg,
            "round": self.round,
            "turns": [{"throws": self.throws, "busted": self.busted,
                       "points": 0 if self.busted else sum(t["points"] for t in self.throws)}],
            "finished": self.finished,
            "winner": self.winner if self.finished else -1,
        }
