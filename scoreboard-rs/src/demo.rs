//! A simulated X01 match in Autodarts' state format, to try the scoreboard without a board.
//! Port of sb/demo.py.
use crate::checkout::checkout;
use crate::segments;
use serde_json::{Value, json};
use std::time::{SystemTime, UNIX_EPOCH};

const DART_EVERY: f64 = 1.3;
const TAKEOUT_PAUSE: f64 = 2.5;
const RESTART_AFTER: f64 = 10.0;

/// The real date and time in seconds: only for times that are saved or come from files (update state,
/// sign-in expiry). The board has no clock battery: after a power cut this starts at 1970 and jumps to
/// today once it is online.
pub fn wall() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

/// The program's own timers (idle, pop-ups, animations, waits): seconds that only move forward.
/// Starts at a large number, so a time of 0 ("never") is never "just now".
pub fn now() -> f64 {
    static START: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
    1e9 + START.get_or_init(std::time::Instant::now).elapsed().as_secs_f64()
}

fn parse(label: &str) -> (i32, i32) {
    match label {
        "Bull" => (25, 2),
        "25" => (25, 1),
        l if l.starts_with('T') => (l[1..].parse().unwrap_or(20), 3),
        l if l.starts_with('D') => (l[1..].parse().unwrap_or(20), 2),
        l => (l.parse().unwrap_or(20), 1),
    }
}

fn neighbours(n: i32) -> [i32; 2] {
    match n {
        20 => [1, 5], 19 => [7, 3], 18 => [4, 1], 17 => [2, 3], 16 => [8, 7], 15 => [10, 2], 14 => [9, 11],
        13 => [6, 4], 12 => [5, 9], 11 => [14, 8], 10 => [6, 15], 9 => [12, 14], 8 => [11, 16], 7 => [16, 19],
        6 => [13, 10], 5 => [20, 12], 4 => [18, 13], 3 => [17, 19], 2 => [15, 17], 1 => [18, 20], 25 => [20, 3],
        n => [n, n],
    }
}

/// Small random numbers (xorshift); the demo needs nothing better.
pub struct Rng(u64);
impl Rng {
    pub fn new() -> Self {
        Rng((now() * 1e6) as u64 | 1)
    }
    pub fn seeded(seed: u64) -> Self {
        Rng(seed | 1)
    }
    pub fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }
    pub fn float(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }
    pub fn below(&mut self, n: u64) -> u64 {
        self.next() % n.max(1)
    }
}

#[derive(Clone)]
struct Throw {
    name: String,
    number: i32,
    multiplier: i32,
    points: i32,
    bed: Option<String>,
}

#[derive(Clone)]
struct State {
    legs: Vec<i32>,
    leg: i32,
    starter: usize,
    points_total: Vec<i32>,
    darts_total: Vec<i32>,
    finished: bool,
    winner: Option<usize>,
    scores: Vec<i32>,
    player: usize,
    round: i32,
    throws: Vec<Throw>,
    visit_start: i32,
    busted: bool,
    next_at: f64,
    visit_over: bool,
}

pub struct DemoMatch {
    pub names: Vec<String>,
    base: i32,
    legs_to_win: i32,
    pub version: u64,
    st: State,
    history: Vec<State>,
    rng: Rng,
}

impl DemoMatch {
    pub fn new(names: Option<Vec<String>>, base: i32, legs_to_win: i32) -> Self {
        let names = names.unwrap_or_else(|| vec!["You".into(), "Guest".into()]);
        let n = names.len();
        let mut d = DemoMatch {
            names,
            base,
            legs_to_win,
            version: 0,
            st: State {
                legs: vec![0; n], leg: 1, starter: 0, points_total: vec![0; n], darts_total: vec![0; n],
                finished: false, winner: None, scores: vec![501; n], player: 0, round: 1, throws: vec![],
                visit_start: 501, busted: false, next_at: 0.0, visit_over: false,
            },
            history: vec![],
            rng: Rng::new(),
        };
        d.new_match();
        d
    }

    fn new_match(&mut self) {
        let n = self.names.len();
        let s = &mut self.st;
        s.legs = vec![0; n];
        s.leg = 1;
        s.starter = 0;
        s.points_total = vec![0; n];
        s.darts_total = vec![0; n];
        s.finished = false;
        s.winner = None;
        self.history.clear();
        self.new_leg();
    }

    fn new_leg(&mut self) {
        self.st.scores = vec![self.base; self.names.len()];
        self.st.player = self.st.starter;
        self.st.round = 1;
        self.new_visit();
    }

    fn new_visit(&mut self) {
        let s = &mut self.st;
        s.throws.clear();
        s.visit_start = s.scores[s.player];
        s.busted = false;
        s.next_at = now() + DART_EVERY;
        s.visit_over = false;
    }

    fn snapshot(&mut self) {
        self.history.push(self.st.clone());
        if self.history.len() > 50 {
            self.history.remove(0);
        }
    }

    /// Advance the simulation; true when the state changed.
    pub fn tick(&mut self, t: f64) -> bool {
        if t < self.st.next_at {
            return false;
        }
        if self.st.finished {
            self.new_match();
        } else if self.st.visit_over {
            self.end_visit();
        } else {
            self.throw();
        }
        self.version += 1;
        true
    }

    fn aim(&self) -> String {
        let rem = self.st.scores[self.st.player];
        if let Some(route) = checkout(rem, 3 - self.st.throws.len() as i32) {
            return route[0].clone();
        }
        if rem > 60 { "T20".into() } else if rem > 40 { "T19".into() } else { (rem - 32).clamp(1, 20).to_string() }
    }

    fn throw(&mut self) {
        self.snapshot();
        let (mut num, mut mult) = parse(&self.aim());
        let r = self.rng.float();
        if r < 0.30 {
        } else if r < 0.65 && mult != 1 {
            mult = 1;
        } else if r < 0.90 {
            let nb = neighbours(num);
            num = nb[self.rng.below(2) as usize];
            mult = 1;
        } else {
            num = 0;
            mult = 0;
        }
        let pts = num * mult;
        let label = if mult == 0 { "Miss".to_string() } else if num == 25 && mult == 2 { "Bull".into() }
            else if num == 25 { "25".into() } else { format!("{}{}", ["S", "D", "T"][(mult - 1) as usize], num) };
        let s = &mut self.st;
        s.throws.push(Throw { name: label, number: num, multiplier: mult, points: pts, bed: None });
        s.darts_total[s.player] += 1;
        let left = s.scores[s.player] - pts;
        if left < 0 || left == 1 || (left == 0 && mult != 2) {
            s.busted = true;
            s.scores[s.player] = s.visit_start;
            s.visit_over = true;
        } else {
            s.scores[s.player] = left;
            s.points_total[s.player] += pts;
            if left == 0 {
                s.legs[s.player] += 1;
                s.visit_over = true;
            } else if s.throws.len() == 3 {
                s.visit_over = true;
            }
        }
        s.next_at = now() + if s.visit_over { TAKEOUT_PAUSE } else { DART_EVERY };
    }

    fn end_visit(&mut self) {
        let n = self.names.len();
        if self.st.scores[self.st.player] == 0 {
            if self.st.legs[self.st.player] >= self.legs_to_win {
                self.st.finished = true;
                self.st.winner = Some(self.st.player);
                self.st.next_at = now() + RESTART_AFTER;
                return;
            }
            self.st.leg += 1;
            self.st.starter = (self.st.starter + 1) % n;
            self.new_leg();
            return;
        }
        self.st.player = (self.st.player + 1) % n;
        if self.st.player == self.st.starter {
            self.st.round += 1;
        }
        self.new_visit();
    }

    pub fn undo(&mut self) -> bool {
        match self.history.pop() {
            Some(s) => {
                self.st = s;
                self.st.next_at = now() + DART_EVERY * 2.0;
                self.version += 1;
                true
            }
            None => false,
        }
    }

    pub fn next_player(&mut self) {
        if !self.st.finished {
            self.snapshot();
            self.end_visit();
            self.version += 1;
        }
    }

    /// Dart `index` of this visit becomes `label`; the visit's score is worked out again.
    pub fn correct(&mut self, index: usize, label: &str) {
        self.snapshot();
        let (num, mult) = segments::parse(label).unwrap_or((0, 0));
        let seg = segments::segment(label);
        let t = Throw {
            name: seg["name"].as_str().unwrap_or("").to_string(), number: num, multiplier: mult, points: num * mult,
            bed: seg["bed"].as_str().map(|b| b.to_string()),
        };
        let s = &mut self.st;
        if index < s.throws.len() {
            s.throws[index] = t;
        } else if s.throws.len() < 3 {
            s.throws.push(t);
        }
        let (mut left, mut busted) = (s.visit_start, false);
        for th in &s.throws {
            left -= th.points;
            if left < 0 || left == 1 || (left == 0 && th.multiplier != 2) {
                busted = true;
                break;
            }
        }
        s.busted = busted;
        s.scores[s.player] = if busted { s.visit_start } else { left };
        s.next_at = now() + TAKEOUT_PAUSE * 2.0;
        self.version += 1;
    }

    pub fn reset_board(&mut self) {
        self.st.next_at = now() + DART_EVERY;
        self.version += 1;
    }

    /// The match in Autodarts' state format.
    pub fn state(&self) -> Value {
        let s = &self.st;
        let stats: Vec<Value> = (0..self.names.len()).map(|i| {
            let avg = if s.darts_total[i] > 0 { s.points_total[i] as f64 / s.darts_total[i] as f64 * 3.0 } else { 0.0 };
            json!({"matchStats": {"average": avg}})
        }).collect();
        let throws: Vec<Value> = s.throws.iter().map(|t| {
            let mut seg = json!({"name": t.name, "number": t.number, "multiplier": t.multiplier});
            if let Some(b) = &t.bed {
                seg["bed"] = json!(b);
            }
            json!({"segment": seg, "points": t.points})
        }).collect();
        let points: i32 = if s.busted { 0 } else { s.throws.iter().map(|t| t.points).sum() };
        json!({
            "id": "demo",
            "variant": "X01",
            "settings": {"baseScore": self.base, "inMode": "Straight", "outMode": "Double"},
            "players": self.names.iter().map(|n| json!({"name": n})).collect::<Vec<_>>(),
            "gameScores": s.scores,
            "scores": s.legs.iter().map(|l| json!({"legs": l, "sets": 0})).collect::<Vec<_>>(),
            "stats": stats,
            "player": s.player,
            "leg": s.leg,
            "round": s.round,
            "turns": [{"throws": throws, "busted": s.busted, "points": points}],
            "finished": s.finished,
            "winner": if s.finished { s.winner.map(|w| w as i64).unwrap_or(-1) } else { -1 },
        })
    }
}
