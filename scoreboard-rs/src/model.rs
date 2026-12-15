//! Turn a raw Autodarts match state (JSON) into what the scoreboard draws. Port of sb/model.py.
use crate::checkout::checkout;
use serde_json::Value;

const NAME_KEYS: [&str; 5] = ["name", "username", "userName", "nickname", "displayName"];

#[derive(Clone, Debug, PartialEq)]
pub struct PlayerView {
    pub name: String,
    pub score: String,
    pub legs: i64,
    pub sets: i64,
    pub average: Option<String>,
    pub active: bool,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct MatchView {
    pub title: String,
    pub players: Vec<PlayerView>,
    pub darts: Vec<String>, // this visit's darts, e.g. ["T20", "5", "D16"]
    pub visit_points: i64,
    pub busted: bool,
    pub checkout: Option<String>,
    pub winner: Option<String>,
    pub bull_off: bool,
}

/// A number (not a bool), truncated like Python's int().
pub fn num(v: Option<&Value>) -> Option<i64> {
    match v {
        Some(Value::Number(n)) => n.as_i64().or_else(|| n.as_f64().map(|f| f.trunc() as i64)),
        _ => None,
    }
}

fn s<'a>(v: Option<&'a Value>) -> Option<&'a str> {
    v.and_then(|v| v.as_str())
}

/// Like Python's str(x or ""): strings as they are, numbers written out, nothing for null/false.
pub fn text_of(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(t)) => t.clone(),
        Some(Value::Number(n)) => n.to_string(),
        Some(Value::Bool(true)) => "True".into(),
        _ => String::new(),
    }
}

fn player_name(p: &Value, i: usize) -> String {
    if let Some(o) = p.as_object() {
        for k in NAME_KEYS {
            if let Some(t) = s(o.get(k)) {
                if !t.trim().is_empty() {
                    return t.trim().to_string();
                }
            }
        }
        if let Some(u) = o.get("user").and_then(|u| u.as_object()) {
            for k in NAME_KEYS {
                if let Some(t) = s(u.get(k)) {
                    if !t.trim().is_empty() {
                        return t.trim().to_string();
                    }
                }
            }
        }
    }
    if let Some(t) = p.as_str() {
        if !t.trim().is_empty() {
            return t.trim().to_string();
        }
    }
    format!("Player {}", i + 1)
}

/// Label of one throw: T20, D16, 5, 25, Bull, Miss.
pub fn dart_label(t: &Value) -> String {
    let seg = t.get("segment");
    let (name, n, m) = match seg {
        Some(Value::Object(o)) => (text_of(o.get("name")).trim().to_string(), num(o.get("number")), num(o.get("multiplier"))),
        Some(Value::Null) | None => (String::new(), None, None),
        Some(other) => (text_of(Some(other)).trim().to_string(), None, None),
    };
    let up = name.to_uppercase();
    if matches!(up.as_str(), "BULL" | "DBULL" | "50") || (n == Some(25) && m == Some(2)) {
        return "Bull".into();
    }
    if matches!(up.as_str(), "25" | "SBULL") || (n == Some(25) && m == Some(1)) {
        return "25".into();
    }
    if matches!(up.as_str(), "OUTSIDE" | "MISS" | "OFF" | "0") || m == Some(0) || n == Some(0) {
        return "Miss".into();
    }
    let digits = |t: &str| !t.is_empty() && t.chars().all(|c| c.is_ascii_digit());
    if (up.starts_with('T') || up.starts_with('D')) && digits(&up[1..]) {
        return up;
    }
    if up.starts_with('S') && digits(&up[1..]) {
        return up[1..].to_string();
    }
    if let (Some(n), Some(m @ 1..=3)) = (n, m) {
        return format!("{}{}", ["", "D", "T"][(m - 1) as usize], n);
    }
    if name.is_empty() { "?".into() } else { name }
}

fn average(stats: Option<&Value>, i: usize) -> Option<String> {
    let s = stats?.as_array()?.get(i)?.as_object()?;
    for part in ["matchStats", "legStats", ""] {
        let src = if part.is_empty() { Some(s) } else { s.get(part).and_then(|v| v.as_object()) };
        if let Some(src) = src {
            if let Some(avg) = src.get("average").and_then(|a| a.as_f64()) {
                if avg > 0.0 {
                    return Some(format!("{avg:.1}"));
                }
            }
        }
    }
    None
}

fn list<'a>(state: &'a Value, key: &str) -> &'a [Value] {
    state.get(key).and_then(|v| v.as_array()).map(|v| v.as_slice()).unwrap_or(&[])
}

pub fn build_view(state: &Value) -> MatchView {
    let players_raw = list(state, "players");
    let scores = list(state, "gameScores");
    let legs_sets = list(state, "scores");
    let empty = serde_json::Map::new();
    let settings = state.get("settings").and_then(|v| v.as_object()).unwrap_or(&empty);
    let active = num(state.get("player"));
    let variant = text_of(state.get("variant"));
    let bull_off = state.get("bullOff").is_some_and(truthy) || variant == "Bull-off";

    let base_score = if variant == "X01" { num(settings.get("baseScore")) } else { None };
    let mut players = Vec::new();
    for (i, p) in players_raw.iter().enumerate() {
        let score = if i < scores.len() { num(scores.get(i)) } else { base_score };
        let ls = legs_sets.get(i).and_then(|v| v.as_object());
        players.push(PlayerView {
            name: player_name(p, i),
            score: score.map(|s| s.to_string()).unwrap_or_else(|| "-".into()),
            legs: ls.and_then(|l| num(l.get("legs"))).unwrap_or(0),
            sets: ls.and_then(|l| num(l.get("sets"))).unwrap_or(0),
            average: average(state.get("stats"), i),
            active: active == Some(i as i64),
        });
    }

    // Header: "501  ·  Double out  ·  Leg 2"
    let mut parts: Vec<String> = Vec::new();
    match base_score {
        Some(b) if variant == "X01" && b != 0 => parts.push(b.to_string()),
        _ if !variant.is_empty() => parts.push(variant.clone()),
        _ => {}
    }
    let in_mode = text_of(settings.get("inMode"));
    if !in_mode.is_empty() && in_mode != "Straight" {
        parts.push(format!("{in_mode} in"));
    }
    let out_mode = text_of(settings.get("outMode"));
    if !out_mode.is_empty() {
        parts.push(format!("{out_mode} out"));
    }
    if let Some(set) = num(state.get("set")) {
        if set > 1 {
            parts.push(format!("Set {set}"));
        }
    }
    if let Some(leg) = num(state.get("leg")).filter(|l| *l != 0) {
        parts.push(format!("Leg {leg}"));
    }
    if let Some(round) = num(state.get("round")).filter(|r| *r != 0) {
        parts.push(format!("Round {round}"));
    }
    let title = if parts.is_empty() { "Match".to_string() } else { parts.join("  ·  ") };
    let mut view = MatchView { title, players, bull_off, ..Default::default() };

    if let Some(turn) = list(state, "turns").last().and_then(|t| t.as_object()) {
        let throws: Vec<&Value> = turn.get("throws").and_then(|t| t.as_array())
            .map(|a| a.iter().filter(|t| t.is_object()).collect()).unwrap_or_default();
        view.darts = throws.iter().map(|t| dart_label(t)).take(3).collect();
        view.visit_points = num(turn.get("points")).unwrap_or(0);
        view.busted = turn.get("busted").is_some_and(truthy) || state.get("turnBusted").is_some_and(truthy);
    }

    // Checkout hint for the player at the board (X01, double out)
    let out_low = out_mode.to_lowercase();
    if variant == "X01" && (out_low == "double" || out_low.is_empty()) {
        if let Some(a) = active.filter(|a| *a >= 0 && (*a as usize) < view.players.len()) {
            if let Some(rem) = num(scores.get(a as usize)) {
                if !view.busted {
                    if let Some(route) = checkout(rem as i32, 3 - view.darts.len() as i32) {
                        view.checkout = Some(route.join("  "));
                    }
                }
            }
        }
    }

    if state.get("finished").is_some_and(truthy) {
        if let Some(w) = num(state.get("winner")).filter(|w| *w >= 0 && (*w as usize) < view.players.len()) {
            view.winner = Some(view.players[w as usize].name.clone());
        }
    }
    view
}

/// Python's truthiness for JSON values.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|f| f != 0.0),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
