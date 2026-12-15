"""Turn a raw Autodarts match state (dict) into what the scoreboard draws."""
from typing import Any, List, Optional

from sb.checkout import checkout

NAME_KEYS = ("name", "username", "userName", "nickname", "displayName")


# Plain classes, not dataclasses: "dataclasses" takes a third of a second to load on the Pi.
class PlayerView:
    def __init__(self, name: str, score: str, legs: int = 0, sets: int = 0,
                 average: Optional[str] = None, active: bool = False):
        self.name, self.score, self.legs, self.sets = name, score, legs, sets
        self.average, self.active = average, active

    def __eq__(self, other) -> bool:
        return isinstance(other, PlayerView) and vars(self) == vars(other)

    def __repr__(self) -> str:
        return f"PlayerView({vars(self)})"


class MatchView:
    def __init__(self, title: str, players: List[PlayerView], darts: Optional[List[str]] = None,
                 visit_points: int = 0, busted: bool = False, checkout: Optional[str] = None,
                 winner: Optional[str] = None, bull_off: bool = False):
        self.title, self.players = title, players
        self.darts = darts if darts is not None else []  # this visit's darts, e.g. ["T20", "5", "D16"]
        self.visit_points, self.busted, self.checkout = visit_points, busted, checkout
        self.winner, self.bull_off = winner, bull_off

    def __eq__(self, other) -> bool:
        return isinstance(other, MatchView) and vars(self) == vars(other)

    def __repr__(self) -> str:
        return f"MatchView({vars(self)})"


def _num(v: Any) -> Optional[int]:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _player_name(p: Any, i: int) -> str:
    if isinstance(p, dict):
        for k in NAME_KEYS:
            if isinstance(p.get(k), str) and p[k].strip():
                return p[k].strip()
        user = p.get("user")
        if isinstance(user, dict):
            for k in NAME_KEYS:
                if isinstance(user.get(k), str) and user[k].strip():
                    return user[k].strip()
    if isinstance(p, str) and p.strip():
        return p.strip()
    return f"Player {i + 1}"


def dart_label(t: dict) -> str:
    """Label of one throw: T20, D16, 5, 25, Bull, Miss."""
    seg = t.get("segment")
    if isinstance(seg, dict):
        name = str(seg.get("name") or "").strip()
        num, mult = _num(seg.get("number")), _num(seg.get("multiplier"))
    else:
        name, num, mult = (str(seg).strip() if seg is not None else ""), None, None
    up = name.upper()
    if up in ("BULL", "DBULL", "50") or (num == 25 and mult == 2):
        return "Bull"
    if up in ("25", "SBULL") or (num == 25 and mult == 1):
        return "25"
    if up in ("OUTSIDE", "MISS", "OFF", "0") or mult == 0 or num == 0:
        return "Miss"
    if up[:1] in ("T", "D") and up[1:].isdigit():
        return up
    if up[:1] == "S" and up[1:].isdigit():
        return up[1:]
    if num is not None and mult in (1, 2, 3):
        return {1: "", 2: "D", 3: "T"}[mult] + str(num)
    return name or "?"


def _average(stats: Any, i: int) -> Optional[str]:
    if not isinstance(stats, list) or i >= len(stats) or not isinstance(stats[i], dict):
        return None
    s = stats[i]
    for part in ("matchStats", "legStats", None):
        src = s.get(part) if part else s
        if isinstance(src, dict):
            avg = src.get("average")
            if isinstance(avg, (int, float)) and avg > 0:
                return f"{avg:.1f}"
    return None


def build_view(state: dict) -> MatchView:
    players_raw = state.get("players") if isinstance(state.get("players"), list) else []
    scores = state.get("gameScores") if isinstance(state.get("gameScores"), list) else []
    legs_sets = state.get("scores") if isinstance(state.get("scores"), list) else []
    settings = state.get("settings") if isinstance(state.get("settings"), dict) else {}
    active = _num(state.get("player"))
    variant = str(state.get("variant") or "")
    bull_off = bool(state.get("bullOff")) or variant == "Bull-off"

    players: List[PlayerView] = []
    base_score = _num(settings.get("baseScore")) if variant == "X01" else None
    for i, p in enumerate(players_raw):
        score = _num(scores[i]) if i < len(scores) else base_score  # before any dart: the starting score
        ls = legs_sets[i] if i < len(legs_sets) and isinstance(legs_sets[i], dict) else {}
        players.append(PlayerView(
            name=_player_name(p, i),
            score=str(score) if score is not None else "-",
            legs=_num(ls.get("legs")) or 0,
            sets=_num(ls.get("sets")) or 0,
            average=_average(state.get("stats"), i),
            active=(i == active),
        ))

    # Header: "501 · Double out · Leg 2 · Set 1"
    parts = []
    base = base_score
    if variant == "X01" and base:
        parts.append(str(base))
    elif variant:
        parts.append(variant)
    in_mode = str(settings.get("inMode") or "")
    if in_mode and in_mode != "Straight":
        parts.append(f"{in_mode} in")
    out_mode = str(settings.get("outMode") or "")
    if out_mode:
        parts.append(f"{out_mode} out")
    if _num(state.get("set")) and _num(state.get("set")) > 1:
        parts.append(f"Set {state['set']}")
    if _num(state.get("leg")):
        parts.append(f"Leg {state['leg']}")
    if _num(state.get("round")):
        parts.append(f"Round {state['round']}")
    view = MatchView(title="  ·  ".join(parts) or "Match", players=players, bull_off=bull_off)

    turns = state.get("turns") if isinstance(state.get("turns"), list) else []
    if turns and isinstance(turns[-1], dict):
        turn = turns[-1]
        throws = [t for t in turn.get("throws") or [] if isinstance(t, dict)]
        view.darts = [dart_label(t) for t in throws][:3]
        view.visit_points = _num(turn.get("points")) or 0
        view.busted = bool(turn.get("busted") or state.get("turnBusted"))

    # Checkout hint for the player at the board (X01, double out)
    if variant == "X01" and out_mode.lower() in ("double", "") and active is not None and active < len(players):
        rem = _num(scores[active]) if active < len(scores) else None
        if rem is not None and not view.busted:
            route = checkout(rem, 3 - len(view.darts))
            if route:
                view.checkout = "  ".join(route)

    winner = _num(state.get("winner"))
    if state.get("finished") and winner is not None and 0 <= winner < len(players):
        view.winner = players[winner].name
    return view
