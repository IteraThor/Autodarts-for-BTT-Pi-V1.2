//! Dart labels (T20, D16, S5, 25, Bull, Miss) as Autodarts segments and board coordinates.
//! Port of sb/segments.py.
use serde_json::{Value, json};

pub const ORDER: [i32; 20] = [20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5];

/// (number, multiplier): T20 -> (20, 3), S5 or 5 -> (5, 1), 25 -> (25, 1), Bull -> (25, 2), Miss -> (0, 0).
pub fn parse(label: &str) -> Option<(i32, i32)> {
    let up = label.trim().to_uppercase();
    match up.as_str() {
        "BULL" => return Some((25, 2)),
        "25" => return Some((25, 1)),
        "MISS" | "" => return Some((0, 0)),
        _ => {}
    }
    let first = up.chars().next()?;
    let mult = match first {
        'S' => 1,
        'D' => 2,
        'T' => 3,
        _ => return up.parse().ok().map(|n| (n, 1)),
    };
    up[1..].parse().ok().map(|n| (n, mult))
}

pub fn coords(label: &str) -> Value {
    let (num, mult) = parse(label).unwrap_or((0, 0));
    if num == 25 {
        return json!({"x": 0.0, "y": if mult == 2 { 0.0 } else { 0.065 }});
    }
    if num == 0 {
        return json!({"x": 0.0, "y": 1.2});
    }
    let idx = ORDER.iter().position(|&n| n == num).unwrap_or(0) as f64;
    let a = (90.0 - 18.0 * idx).to_radians();
    let r = match mult { 2 => 0.976, 3 => 0.606, _ => 0.79 };
    let round4 = |v: f64| (v * 10000.0).round() / 10000.0;
    json!({"x": round4(r * a.cos()), "y": round4(r * a.sin())})
}

/// The segment object play.autodarts.io sends with a dart.
pub fn segment(label: &str) -> Value {
    let (num, mult) = parse(label).unwrap_or((0, 0));
    if num == 0 {
        return json!({"name": "Miss", "number": 0, "bed": "Outside", "multiplier": 0});
    }
    if num == 25 {
        return json!({"name": if mult == 2 { "Bull" } else { "25" }, "number": 25,
                      "bed": if mult == 2 { "Double" } else { "Single" }, "multiplier": mult});
    }
    let bed = match mult { 2 => "Double", 3 => "Triple", _ => "SingleOuter" };
    let letter = ["S", "D", "T"][(mult - 1).clamp(0, 2) as usize];
    json!({"name": format!("{letter}{num}"), "number": num, "bed": bed, "multiplier": mult})
}
