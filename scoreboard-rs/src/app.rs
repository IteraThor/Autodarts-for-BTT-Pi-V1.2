//! The scoreboard app: state, taps, and every screen. Port of App in scoreboard.py (same layout,
//! same texts, same files).
use crate::boot::{log, sd_notify, uptime};
use crate::demo::{DemoMatch, now, wall};
use crate::fb::{FrameBuffer, Touch};
use crate::gfx::{self, Canvas, Rect, Rgb, H, W, mix};
use crate::lang;
use crate::model::{self, MatchView, PlayerView};
use crate::net::{KEEP_FINISHED, Link, Shared, State};
use crate::segments::{self, ORDER};
use crate::system;
use crate::theme::{self, BOT_BG, BRIGHT_GREEN, BRIGHT_RED, BUST_BG, BUST_BOX, CHECKOUT, IDLE_CLOCK, IDLE_DATE, ON_DARK,
                   TAKEOUT_BG, TAKEOUT_EDGE, THEME_NAMES};
use crate::ui::{self, Act, B, Button, D, M, SB, card, text};
use crate::wifi;
use serde_json::{Map, Value, json};
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tiny_skia::Pixmap;

const HEADER_H: i32 = 52;
const CONTROLS_SHOW: f64 = 3.0;
const ASSUME_FOR: f64 = 45.0;
const DIM_AFTER: i64 = 5;
const DIM_LEVEL: u32 = 70;
const ROW_GAP: i32 = 6;
const EDGE: i32 = 6;
const MAX_LEGS: i64 = 11;
const MAX_SETS: i64 = 11;
const MAX_PLAYERS: usize = 6;
const BOT_LEVELS: i64 = 11;
const MAX_NAME: usize = 20;
const MAX_PASSWORD: usize = 63;
const BUTTONS_Y: i32 = 524;
const WHEEL: Rect = Rect::new(16, 16, 300, H - 32);
const WHEEL_ROW: i32 = 92;
const DAY_HOURS: (u32, u32) = (7, 19);
const KB_LETTERS: [&str; 3] = ["qwertzuiopü", "asdfghjklöä", "yxcvbnm"];
const KB_SYMBOLS: [&str; 3] = ["1234567890", "@#€_&-+()/", "*\"':;!?"];
const KB_SYMBOLS2: [&str; 3] = ["~`|$^°={}\\", "%[]<>£¥¢©§", "´¨•¿¡«»"];

pub fn on_pi() -> bool {
    cfg!(target_os = "linux") && std::env::var_os("DISPLAY").is_none() && std::env::var_os("WAYLAND_DISPLAY").is_none()
}

#[derive(Default, Clone)]
pub struct Args {
    pub demo: bool,
    pub snapshot: Option<String>,
    pub after: f64,
    pub follow: Option<String>,
    pub log: bool,
    pub view: Option<String>,        // PC testing: open this screen
    pub taps: Vec<(i32, i32, f64)>,  // PC testing: tap here at this second
    pub lang: Option<String>,
    pub look: Option<String>,
    pub offline: bool,               // PC testing: no Autodarts connection, the start screen as if online
}

#[derive(Default, Clone)]
struct Kb {
    text: String,
    index: Option<usize>,
    shift: bool,
    purpose: &'static str, // name | wifi | user | pass
    sym: u8,
    ssid: String,
}

struct Grab {
    y: i32,
    pos: f64,
    trail: Vec<(f64, i32)>,
    moved: bool,
    stopped: bool,
}

struct Fix {
    index: usize,
    was: String,
    pos: f64,
    target: Option<f64>,
    grab: Option<Grab>,
    t: f64,
    rate: f64,
}

pub struct App {
    args: Args,
    cfg: Value,
    data: PathBuf,
    version: String,
    shared: Shared,
    snap: State,
    demo: Option<DemoMatch>,
    link: Option<Arc<Link>>,
    assume_until: f64,
    assumed: bool,
    picture_only: bool,
    pending_start: Option<Value>,
    identity_saved: String,
    avatar_hash: (usize, u64),
    background_started: bool,
    started_at: f64,
    menu_open: bool,
    buttons: Vec<Button>,
    pressed: Option<Button>,
    dirty: bool,
    seen: (u64, u64),
    last_second: i64,
    active_at: f64,
    dimmed: bool,
    activity_seen: String,
    match_running: bool,
    in_match_view: bool,
    controls_until: f64,
    player_edit: Option<usize>,
    fix: Option<Fix>,
    takeout: bool,
    login_user: String,
    login_hidden: bool,
    fb: Option<FrameBuffer>,
    power_msg: Arc<Mutex<String>>,
    kb: Kb,
    view: String,
    rules_from: String,
    confirm_end: bool,
    setup: Map<String, Value>,
    confirm: String,
    sw_asked: Arc<Mutex<(f64, &'static str)>>,
    sys_seen: u64,
    avatar_cache: Option<(usize, i32, Option<Pixmap>)>,
    net_seen: (&'static str, i32),
    canvas: Canvas,
    start_picture_key: String,
    quit: bool,
    t_display: f64,
}

fn read_json(p: &PathBuf) -> Value {
    std::fs::read_to_string(p).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or(Value::Null)
}

fn local_now() -> chrono::DateTime<chrono::Local> {
    chrono::Local::now()
}

fn fget(v: &Value, k: &str) -> f64 {
    v.get(k).and_then(|x| x.as_f64()).unwrap_or(0.0)
}

fn sget(v: &Value, k: &str) -> String {
    model::text_of(v.get(k))
}

fn py_round(x: f64) -> f64 {
    x.round_ties_even()
}

impl App {
    pub fn new(args: Args) -> App {
        let data = std::env::var_os("SCOREBOARD_DATA").map(PathBuf::from)
            .unwrap_or_else(|| std::env::current_dir().unwrap_or_default());
        let exe_dir = crate::program_dir();
        let version = std::fs::read_to_string(exe_dir.join("..").join("VERSION")).ok()
            .map(|v| v.trim().to_string()).filter(|v| !v.is_empty()).unwrap_or_else(|| "dev".into());
        let cfg = read_json(&data.join("config.json"));
        let shared = Shared::default();
        let demo = args.demo.then(|| DemoMatch::new(None, 501, 2));
        if args.offline {
            shared.set(|s| {
                s.status = "online".into();
                s.status_text = "Online".into();
            });
        }
        let link = if args.demo || args.offline { None } else {
            let follow = args.follow.as_ref().map(|m| {
                let re = regex::Regex::new(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}").unwrap();
                let low = m.to_lowercase();
                re.find_iter(&low).last().map(|x| x.as_str().to_string()).unwrap_or(m.clone())
            });
            let bm = cfg.get("board_manager").and_then(|v| v.as_str()).unwrap_or("http://127.0.0.1:3180").to_string();
            let raw = args.log.then(|| data.join("live-log.txt").to_string_lossy().to_string());
            Some(Link::new(shared.clone(), data.join("secrets.json").to_string_lossy().to_string(), bm, follow, raw))
        };
        let mut app = App {
            args, cfg, data, version, shared, snap: State::default(), demo, link, assume_until: 0.0, assumed: false,
            picture_only: false, pending_start: None, identity_saved: String::new(), avatar_hash: (0, 0),
            background_started: false, started_at: now(), menu_open: false, buttons: vec![], pressed: None, dirty: true,
            seen: (u64::MAX, u64::MAX), last_second: -1, active_at: now(), dimmed: false, activity_seen: String::new(),
            match_running: false, in_match_view: false, controls_until: 0.0, player_edit: None, fix: None,
            takeout: false, login_user: String::new(), login_hidden: false, fb: None,
            power_msg: Arc::new(Mutex::new(String::new())), kb: Kb { shift: true, purpose: "name", ..Kb::default() },
            view: "main".into(), rules_from: "main".into(), confirm_end: false, setup: Map::new(), confirm: String::new(),
            sw_asked: Arc::new(Mutex::new((0.0, ""))), sys_seen: u64::MAX, avatar_cache: None, net_seen: wifi::state(),
            canvas: Canvas::new(W, H), start_picture_key: String::new(), quit: false, t_display: 0.0,
        };
        // Feels instant: a board that was signed in before shows the account and a ready start screen at once.
        if app.link.as_ref().is_some_and(|l| l.has_refresh_token()) {
            let ident = read_json(&app.identity_file());
            if !sget(&ident, "user").is_empty() {
                let avatar = std::fs::read(app.avatar_file()).ok().map(Arc::new);
                app.shared.set(|s| {
                    let g = |k: &str, cur: &String| { let v = sget(&ident, k); if v.is_empty() { cur.clone() } else { v } };
                    s.user = g("user", &s.user);
                    s.user_id = g("user_id", &s.user_id);
                    s.board_id = g("board_id", &s.board_id);
                    s.board_name = g("board_name", &s.board_name);
                    if let Some(b) = ident.get("boards").and_then(|b| b.as_array()) {
                        s.boards = b.iter().map(|x| crate::net::Board { id: sget(x, "id"), name: sget(x, "name") }).collect();
                    }
                    if avatar.is_some() {
                        s.avatar = avatar;
                    }
                });
                app.identity_saved = app.identity_key();
                app.assume_until = now() + ASSUME_FOR;
            }
        }
        app.setup = app.load_setup();
        lang::set_language(app.setup.get("lang").and_then(|v| v.as_str()).unwrap_or("en"));
        if let Some(l) = app.args.lang.clone() {
            lang::set_language(&l);
        }
        let look = app.args.look.clone().unwrap_or_else(|| app.ss("theme"));
        let (name, mode) = match look.split_once(':') {
            Some((n, m)) => (n.to_string(), m.to_string()),
            None => (look.clone(), app.wanted_mode(None)),
        };
        app.apply_theme(if name.is_empty() { "sapphire" } else { &name }, &mode);
        ui::prepare();
        app.back_after_update();
        if let Some(v) = app.args.view.clone() {
            app.view = v;
        }
        app
    }

    fn identity_file(&self) -> PathBuf {
        self.data.join("identity.json")
    }
    fn avatar_file(&self) -> PathBuf {
        self.data.join("avatar.img")
    }
    fn setup_file(&self) -> PathBuf {
        self.data.join("last_game.json")
    }
    fn start_picture(&self) -> PathBuf {
        self.data.join("start-screen.bgr")
    }

    fn apply_theme(&self, name: &str, mode: &str) {
        theme::set_theme(name, mode);
        ui::clear_cache();
    }

    // --- setup values ----------------------------------------------------------------------------
    fn si(&self, k: &str) -> i64 {
        model::num(self.setup.get(k)).unwrap_or(0)
    }
    fn ss(&self, k: &str) -> String {
        self.setup.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string()
    }
    fn players(&self) -> Vec<Value> {
        self.setup.get("players").and_then(|p| p.as_array()).cloned().unwrap_or_default()
    }
    fn players_mut(&mut self) -> &mut Vec<Value> {
        if !self.setup.get("players").is_some_and(|p| p.is_array()) {
            self.setup.insert("players".into(), json!([]));
        }
        self.setup.get_mut("players").unwrap().as_array_mut().unwrap()
    }
    fn recent(&self) -> Vec<String> {
        self.setup.get("recent").and_then(|r| r.as_array())
            .map(|a| a.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect()).unwrap_or_default()
    }
    fn set_recent(&mut self, first: &str) {
        let rest: Vec<String> = self.recent().into_iter().filter(|r| r.to_lowercase() != first.to_lowercase()).take(9).collect();
        let mut all = vec![first.to_string()];
        all.extend(rest);
        self.setup.insert("recent".into(), json!(all));
    }

    fn load_setup(&self) -> Map<String, Value> {
        let mut setup: Map<String, Value> = json!({
            "base": 501, "in": "Straight", "out": "Double", "bulloff": "Off", "bull": "25/50", "rounds": 50,
            "mode": "legs", "legs": 1, "sets": 1, "dim_after": DIM_AFTER, "idle_screen": "dim", "match_bright": true,
            "colors": "dark", "players": [{"kind": "me"}, {"kind": "guest", "name": "Guest"}], "recent": [],
        }).as_object().cloned().unwrap();
        if let Value::Object(saved) = read_json(&self.setup_file()) {
            for (k, v) in saved {
                setup.insert(k, v);
            }
        }
        if let Some(Value::Array(g)) = setup.remove("guests") {
            let mut p = vec![json!({"kind": "me"})];
            p.extend(g.into_iter().map(|n| json!({"kind": "guest", "name": n})));
            setup.insert("players".into(), json!(p));
        }
        // 1.0.1 kept light / dark under "mode", which is also legs / sets: moved to its own key
        if let Some(m) = setup.get("mode").and_then(|m| m.as_str()).filter(|m| matches!(*m, "dark" | "light" | "auto")) {
            let m = m.to_string();
            setup.insert("colors".into(), json!(m));
            setup.insert("mode".into(), json!("legs"));
        }
        setup
    }

    fn save_setup(&self) {
        if let Ok(t) = serde_json::to_string(&Value::Object(self.setup.clone())) {
            let _ = std::fs::write(self.setup_file(), t);
        }
    }

    fn avatar_key(&mut self) -> u64 {
        let Some(a) = self.shared.lock().avatar.clone() else { return 0 };
        let ptr = Arc::as_ptr(&a) as usize;
        if self.avatar_hash.0 != ptr {
            use std::hash::{Hash, Hasher};
            let mut h = std::collections::hash_map::DefaultHasher::new();
            a.hash(&mut h);
            self.avatar_hash = (ptr, h.finish());
        }
        self.avatar_hash.1
    }

    fn identity_key(&mut self) -> String {
        let av = self.avatar_key();
        let s = self.shared.lock();
        let ids: Vec<&str> = s.boards.iter().map(|b| b.id.as_str()).collect();
        format!("{}|{}|{}|{}|{:?}|{}", s.user, s.user_id, s.board_id, s.board_name, ids, av)
    }

    /// Remember who is signed in, for an instant start screen next time (only when it changed).
    fn save_identity(&mut self) {
        let key = self.identity_key();
        let s = self.shared.snapshot();
        if key == self.identity_saved || s.user.is_empty() {
            return;
        }
        self.identity_saved = key;
        let boards: Vec<Value> = s.boards.iter().map(|b| json!({"id": b.id, "name": b.name})).collect();
        let v = json!({"user": s.user, "user_id": s.user_id, "board_id": s.board_id, "board_name": s.board_name, "boards": boards});
        let _ = std::fs::write(self.identity_file(), v.to_string());
        if let Some(a) = &s.avatar {
            let _ = std::fs::write(self.avatar_file(), a.as_slice());
        }
    }

    fn forget_identity(&mut self) {
        self.assume_until = 0.0;
        self.pending_start = None;
        self.identity_saved.clear();
        for p in [self.identity_file(), self.avatar_file(), self.start_picture()] {
            let _ = std::fs::remove_file(p);
        }
    }

    /// The scoreboard was restarted by an update started on this screen: show how it went.
    fn back_after_update(&mut self) {
        let st = system::update_state();
        // only once (the mark is removed), and only with a sane clock: after a power cut the date starts at
        // 1970 and every saved time would look like "just now"
        let Some(at) = self.setup.remove("sw_update_at").and_then(|v| v.as_f64()) else { return };
        self.save_setup();
        let (age, done_ago) = (wall() - at, wall() - fget(&st, "finished"));
        if (0.0..1800.0).contains(&age) && (sget(&st, "phase") == "restarting" || (0.0..180.0).contains(&done_ago)) {
            self.view = "software".into();
        }
    }

    fn start_background(&mut self) {
        self.background_started = true;
        if on_pi() {
            log("scoreboard", &format!("First picture {:.2} s after boot, {:.0} ms after the program started (display ready {:.2} s)",
                                       uptime(), crate::boot::since_start() * 1000.0, self.t_display));
        }
        sd_notify("READY=1");
        if let Some(l) = &self.link {
            l.start();
        }
        wifi::start();
    }

    fn toast(&self, s: &str, ok: bool) {
        self.shared.say(s, ok);
    }

    fn rotated(&self) -> bool {
        self.cfg.get("rotate").and_then(|r| r.as_i64()) == Some(180)
    }

    // --- display -----------------------------------------------------------------------------------
    fn present(&mut self) {
        if self.fb.is_none() {
            return;
        }
        let mut bgr = self.canvas.to_bgr();
        if self.dimmed {
            let mode = self.ss("idle_screen");
            match mode.as_str() {
                "clock" | "black" => bgr = Self::idle_picture(&mode),
                _ => bgr.iter_mut().for_each(|b| *b = (*b as u32 * DIM_LEVEL / 255) as u8),
            }
        }
        if self.rotated() {
            rotate_bgr(&mut bgr);
        }
        if let Some(fb) = self.fb.as_mut() {
            fb.show(&bgr);
        }
    }

    /// What the screen shows when nobody uses it (Settings > Energy): the big clock or black.
    fn idle_picture(mode: &str) -> Vec<u8> {
        let mut c = Canvas::new(W, H);
        c.fill((0, 0, 0));
        if mode == "clock" {
            let t = local_now();
            if let Some(d) = gfx::big_number(&t.format("%H:%M").to_string(), W - 200, 280, IDLE_CLOCK, 1.0, D) {
                let r = Rect::anchored(d.width() as i32, d.height() as i32, (W / 2, H / 2 - 36), "center");
                c.blit(&d, r.x, r.y);
            }
            text(&mut c, &t.format("%A, %d %B").to_string(), 44, IDLE_DATE, (W / 2, H / 2 + 150), "center", W - 100, M);
        }
        c.to_bgr()
    }

    fn wake(&mut self) {
        if self.dimmed {
            self.dimmed = false;
            self.dirty = true;
        }
    }

    fn to_canvas(&self, x: i32, y: i32) -> (i32, i32) {
        if self.rotated() { (W - 1 - x, H - 1 - y) } else { (x, y) }
    }

    fn wanted_mode(&self, at: Option<f64>) -> String {
        let mode = self.ss("colors");
        if mode == "auto" {
            let t = at.map(|s| chrono::DateTime::from_timestamp(s as i64, 0).map(|d| d.with_timezone(&chrono::Local)))
                .flatten().unwrap_or_else(local_now);
            use chrono::Timelike;
            let h = t.hour();
            return if DAY_HOURS.0 <= h && h < DAY_HOURS.1 { "light".into() } else { "dark".into() };
        }
        if mode == "light" { "light".into() } else { "dark".into() }
    }

    fn wheel_busy(&self) -> bool {
        self.fix.as_ref().is_some_and(|f| f.grab.is_some() || f.target.is_some())
    }

    fn is_pressed(&self, b: &Button) -> bool {
        self.pressed.as_ref().is_some_and(|p| p.same(b))
    }

    /// Draws b and makes it tappable.
    fn push(&mut self, c: &mut Canvas, b: Button) -> Button {
        let p = self.is_pressed(&b);
        b.draw(c, p);
        self.buttons.push(b.clone());
        b
    }

    fn add_button(&mut self, c: &mut Canvas, r: Rect, label: &str, act: Act, color: Option<Rgb>, fg: Option<Rgb>, size: i32) -> Button {
        let mut b = Button::new(r, label, act).size(size);
        if let Some(col) = color {
            b = b.color(col);
        }
        if let Some(f) = fg {
            b = b.fg(f);
        }
        self.push(c, b)
    }

    // --- main loop ---------------------------------------------------------------------------------
    pub fn run(&mut self) {
        let (tx, rx) = std::sync::mpsc::channel::<Touch>();
        if on_pi() {
            self.fb = FrameBuffer::open();
            if self.fb.is_some() {
                crate::fb::start_touch((W, H), tx.clone());
            }
        }
        self.t_display = uptime();
        let started = now();
        let mut taps: Vec<(f64, Touch)> = vec![];
        for (x, y, at) in self.args.taps.clone() {
            taps.push((started + at, Touch::Down(x, y)));
            taps.push((started + at + 0.08, Touch::Up(x, y)));
        }
        loop {
            let wait = if !self.background_started { 0 } else if self.wheel_busy() { 20 } else { 50 };
            let mut events = vec![];
            if let Ok(e) = rx.recv_timeout(Duration::from_millis(wait)) {
                events.push(e);
                events.extend(rx.try_iter());
            }
            let t = now();
            while let Some(i) = taps.iter().position(|(at, _)| *at <= t) {
                events.push(taps.remove(i).1);
            }
            for e in events {
                self.on_touch(e);
            }
            if self.quit {
                return;
            }
            self.tick(now());
            if self.dirty {
                self.seen = (self.shared.lock().version, self.demo.as_ref().map(|d| d.version).unwrap_or(u64::MAX));
                let t0 = std::time::Instant::now();
                self.draw(now());
                let t1 = std::time::Instant::now();
                self.present();
                if std::env::var_os("SB_TIMING").is_some() {
                    log("timing", &format!("draw {:.1} ms, present {:.1} ms", (t1 - t0).as_secs_f64() * 1e3, t1.elapsed().as_secs_f64() * 1e3));
                }
                self.dirty = false;
                if !self.background_started {
                    self.start_background();
                }
            }
            if let Some(path) = self.args.snapshot.clone() {
                if now() - started >= self.args.after {
                    let _ = self.canvas.pm.save_png(&path);
                    return;
                }
            }
        }
    }

    fn on_touch(&mut self, e: Touch) {
        match e {
            Touch::Down(x, y) => {
                self.active_at = now();
                if self.dimmed {
                    self.wake();
                    self.pressed = Some(Button::new(Rect::default(), "", Act::Nothing));
                    return;
                }
                let p = self.to_canvas(x, y);
                self.pressed = self.buttons.iter().rev().find(|b| b.rect.contains(p)).cloned();
                if self.pressed.as_ref().is_some_and(|b| b.wheel) {
                    self.wheel_grab(p);
                }
                if self.pressed.is_none() && self.fix.is_some() {
                    self.fix = None;
                    self.pressed = Some(Button::new(Rect::default(), "", Act::Nothing));
                }
                if self.pressed.is_none() && self.menu_open {
                    self.menu_open = false;
                    self.confirm_end = false;
                }
                if self.pressed.is_none() && self.player_edit.is_some() {
                    self.player_edit = None;
                }
                if self.in_match_view && !self.menu_open && self.fix.is_none() {
                    self.controls_until = now() + CONTROLS_SHOW;
                }
                self.dirty = true;
            }
            Touch::Move(x, y) => {
                if self.pressed.as_ref().is_some_and(|b| b.wheel) {
                    let p = self.to_canvas(x, y);
                    self.wheel_drag(p);
                    self.dirty = true;
                }
            }
            Touch::Up(x, y) => {
                let p = self.to_canvas(x, y);
                let b = self.pressed.take();
                match b {
                    Some(b) if b.wheel => self.wheel_release(p),
                    Some(b) if b.rect.contains(p) => {
                        let before = self.confirm.clone();
                        self.act(b.act);
                        if !self.confirm.is_empty() && self.confirm == before {
                            self.confirm.clear(); // another tap cancels a pending "Tap again"
                        }
                    }
                    _ => self.confirm.clear(),
                }
                self.dirty = true;
            }
        }
    }

    fn tick(&mut self, t: f64) {
        if let Some(d) = self.demo.as_mut() {
            if d.tick(t) {
                self.dirty = true;
            }
        }
        let (ver, activity) = {
            let s = self.shared.lock();
            (s.version, format!("{}|{}|{:?}|{}|{:?}|{}|{}", s.status, s.board_status, s.match_id, s.match_rev, s.login,
                                s.starting, self.demo.as_ref().map(|d| d.version as i64).unwrap_or(-1)))
        };
        let dver = self.demo.as_ref().map(|d| d.version).unwrap_or(u64::MAX);
        if ver != self.seen.0 || dver != self.seen.1 {
            self.dirty = true;
            if activity != self.activity_seen {
                self.activity_seen = activity; // a dart, a new match, sign-in ...: the picture wakes up
                self.active_at = t;
                self.wake();
            }
        }
        if let Some(link) = self.link.clone() {
            let (real, starting) = {
                let s = self.shared.lock();
                (s.status.clone(), s.starting)
            };
            if real == "online" {
                self.assume_until = 0.0;
                if let Some(st) = self.pending_start.take() {
                    link.start_match(st);
                }
                self.save_identity();
            } else if real == "login" {
                self.assume_until = 0.0;
                self.pending_start = None;
            } else if self.pending_start.is_some() && t >= self.assume_until {
                self.pending_start = None;
                self.toast("No connection - the match did not start", false);
                self.dirty = true;
            }
            if self.pending_start.is_some() || starting {
                self.dirty = true;
            }
        }
        let dim_after = self.setup.get("dim_after").and_then(|v| v.as_i64()).unwrap_or(DIM_AFTER);
        let match_bright = self.setup.get("match_bright").map(model::truthy).unwrap_or(true);
        if !self.dimmed && dim_after > 0 && t - self.active_at > dim_after as f64 * 60.0 && self.pressed.is_none()
            && !self.wheel_busy() && self.power_msg.lock().unwrap().is_empty() && !(self.in_match_view && match_bright)
        {
            self.dimmed = true;
            self.dirty = true;
        }
        let sys = system::get();
        if sys.version != self.sys_seen {
            self.sys_seen = sys.version;
            if let Some((msg, ok)) = system::take_message() {
                self.toast(&msg, ok);
                if !ok {
                    self.power_msg.lock().unwrap().clear(); // restart/shut down refused: back to the screen
                }
            }
            self.dirty = true;
        }
        let w = wifi::state();
        if w != self.net_seen {
            let came_up = matches!(self.net_seen.0, "none" | "unknown") && !matches!(w.0, "none" | "unknown");
            self.net_seen = w;
            self.dirty = true;
            if came_up && self.shared.lock().status == "offline" {
                self.retry_now();
            }
        }
        if self.controls_until > 0.0 && t >= self.controls_until {
            self.controls_until = 0.0;
            self.dirty = true;
        }
        if wall() as i64 != self.last_second {   // the shown clock's second (real time)
            self.last_second = wall() as i64;
            let mode = self.wanted_mode(None);
            if self.last_second % 60 == 0 && mode != theme::t().mode {
                self.apply_theme(theme::t().name, &mode); // "By time": day or evening has begun
                self.dirty = true;
            }
            if self.last_second % 10 == 0 && (self.view == "settings" || self.view == "wifi"
                || (self.view == "keyboard" && self.kb.purpose == "wifi")) {
                system::hold_portal(); // Wi-Fi settings open: the setup portal keeps its own Wi-Fi closed
            }
            let toast = self.shared.lock().toast.clone();
            if !self.in_match_view || self.controls_until > t - 1.5 || self.view == "keyboard" || self.dimmed
                || toast.is_some_and(|(_, ok, at)| !ok && t - at < 4.0) {
                self.dirty = true;
            }
        }
        if self.wheel_step(t) {
            self.dirty = true;
        }
    }

    // --- actions ---------------------------------------------------------------------------------------
    fn act(&mut self, a: Act) {
        match a {
            Act::Nothing => {}
            Act::OpenSetup => self.view = "setup".into(),
            Act::OpenRules => {
                self.rules_from = if self.view == "setup" { "setup".into() } else { "main".into() };
                self.view = "rules".into();
            }
            Act::CloseRules => {
                self.save_setup(); // kept even if no match is started now
                self.view = self.rules_from.clone();
            }
            Act::CloseView => {
                self.view = "main".into();
                self.menu_open = false;
            }
            Act::OpenSettings => {
                self.menu_open = false;
                self.confirm.clear();
                self.view = "settings".into();
                system::run(|| {
                    system::check_clock();
                    system::scan()
                }, "check");
            }
            Act::SettingsBack => {
                self.confirm.clear();
                self.view = "main".into();
            }
            Act::ShowLogin => {
                self.login_hidden = false;
                self.view = "main".into();
            }
            Act::HideLogin => {
                self.login_hidden = true;
                self.view = "main".into();
            }
            Act::RetryNow => self.retry_now(),
            Act::SignInAgain => {
                self.menu_open = false;
                if let Some(l) = &self.link {
                    l.sign_out();
                    l.retry_now();
                }
            }
            Act::SignOut => {
                self.menu_open = false;
                self.view = "main".into();
                if let Some(l) = self.link.clone() {
                    self.forget_identity();
                    l.sign_out();
                    self.toast("Signed out", true);
                }
            }
            Act::OpenMenu => self.menu_open = !self.menu_open,
            Act::MenuNewMatch => {
                self.menu_open = !self.menu_open;
                self.view = "setup".into();
            }
            Act::EndMatch => self.end_match(),
            Act::EndNow => {
                self.confirm_end = true; // end_match's own second-tap check is already done here
                self.end_match();
            }
            Act::OpenBoards => {
                self.menu_open = false;
                self.view = "boards".into();
            }
            Act::PickBoard(id) => {
                self.view = "main".into();
                if let Some(l) = &self.link {
                    l.choose_board(&id);
                    self.toast("Board changed", true);
                }
            }
            Act::Quit => self.quit = true,
            Act::SetOption(k, v) => {
                self.setup.insert(k, v);
            }
            Act::Step(k, delta, top) => {
                let v = (self.si(&k) + delta).clamp(1, top);
                self.setup.insert(k, json!(v));
            }
            Act::EditPlayer(i) => self.player_edit = Some(i),
            Act::AddMe => {
                if self.players().len() < MAX_PLAYERS {
                    self.players_mut().insert(0, json!({"kind": "me"}));
                }
            }
            Act::AddBot => {
                if self.players().len() < MAX_PLAYERS {
                    let lvl = self.setup.get("bot_level").cloned().unwrap_or(json!(5));
                    let spd = self.setup.get("bot_speed").cloned().unwrap_or(json!("realistic"));
                    self.players_mut().push(json!({"kind": "bot", "level": lvl, "speed": spd}));
                    self.player_edit = Some(self.players().len() - 1); // straight to its level
                }
            }
            Act::NewPlayer => self.open_keyboard(None),
            Act::PlayerAction(what) => self.player_action(what),
            Act::Key(ch) => self.key(&ch),
            Act::KeySpecial(what) => self.key_special(what),
            Act::UseName(n) => self.use_name(&n),
            Act::AddRecent(n) => {
                self.kb = Kb { shift: true, purpose: "name", ..Kb::default() };
                self.use_name(&n);
            }
            Act::StartMatch => self.start_match(),
            Act::Undo => {
                if let Some(d) = self.demo.as_mut() {
                    d.undo();
                    self.toast("Undo", true);
                } else if let Some(l) = &self.link {
                    l.undo();
                }
            }
            Act::NextPlayer => {
                if let Some(d) = self.demo.as_mut() {
                    d.next_player();
                    self.toast("Next player", true);
                } else if let Some(l) = &self.link {
                    l.next_player();
                }
            }
            Act::ResetBoard => {
                if let Some(d) = self.demo.as_mut() {
                    d.reset_board();
                    self.toast("Board reset", true);
                } else if let Some(l) = &self.link {
                    l.reset_board();
                }
            }
            Act::Calibrate => {
                if self.demo.is_some() {
                    self.toast("Calibrating board ...", true);
                } else if let Some(l) = &self.link {
                    l.calibrate_board();
                }
            }
            Act::KeepControls(a) => {
                self.act(*a);
                self.controls_until = now() + CONTROLS_SHOW;
            }
            Act::TapTwice(key, a) => {
                if self.confirm == key {
                    self.act(*a);
                    self.confirm.clear();
                } else {
                    self.confirm = key.to_string();
                }
            }
            Act::OpenFix(i, darts) => {
                let label = darts.get(i).cloned().unwrap_or_default();
                let f = ui::field_name(&label);
                let num = segments::parse(if f.is_empty() { "Miss" } else { &f }).map(|x| x.0).unwrap_or(0);
                let start = ORDER.iter().position(|n| *n == num).unwrap_or(0);
                self.fix = Some(Fix { index: i, was: label, pos: start as f64, target: None, grab: None, t: now(), rate: 14.0 });
                self.controls_until = 0.0;
            }
            Act::FixPick(label) => {
                if let Some(f) = self.fix.take() {
                    if let Some(d) = self.demo.as_mut() {
                        d.correct(f.index, &label);
                    } else if let Some(l) = &self.link {
                        l.correct_dart(f.index, label);
                    }
                }
            }
            Act::CloseFix => self.fix = None,
            Act::SetMode(m) => {
                self.setup.insert("colors".into(), json!(m));
                self.save_setup();
                self.apply_theme(theme::t().name, &self.wanted_mode(None));
            }
            Act::SetLook(name) => {
                self.apply_theme(&name, &self.wanted_mode(None));
                self.setup.insert("theme".into(), json!(name));
                self.save_setup();
            }
            Act::SetLanguage(code) => {
                lang::set_language(&code);
                self.setup.insert("lang".into(), json!(code));
                self.save_setup();
            }
            Act::OpenEnergy => {
                self.confirm.clear();
                self.view = "energy".into();
            }
            Act::EnergyOption(k, v) => {
                self.setup.insert(k, v);
                self.save_setup();
            }
            Act::IdleNow => self.dimmed = true,
            Act::OpenSoftware => {
                self.confirm.clear();
                self.view = "software".into();
                let st = system::update_state();
                if on_pi() && wall() - fget(&st, "checked") > 600.0 && !software_working(&st) {
                    self.software_do("check");
                }
            }
            Act::SoftwareBack => {
                self.confirm.clear();
                self.view = "settings".into();
            }
            Act::SoftwareDo(what) => self.software_do(what),
            Act::Power(action, msg) => {
                *self.power_msg.lock().unwrap() = msg.to_string();
                self.dirty = true;
                let (pm, sh) = (self.power_msg.clone(), self.shared.clone());
                std::thread::spawn(move || {
                    let (m, ok) = system::power(action);
                    if !ok {
                        pm.lock().unwrap().clear();
                        sh.say(&m, false);
                    }
                });
            }
            Act::OpenWifi => {
                self.confirm.clear();
                self.view = "wifi".into();
                system::run(system::scan, "scan");
            }
            Act::WifiBack => self.view = "settings".into(),
            Act::PickNetwork(ssid) => {
                let st = system::get();
                let Some(n) = st.networks.iter().find(|n| n.ssid == ssid).cloned() else { return };
                if n.active || !st.busy.is_empty() {
                    return;
                }
                if n.known || !n.secure {
                    system::run(move || system::connect(&n.ssid, None), "connect");
                } else {
                    self.kb = Kb { purpose: "wifi", ssid: n.ssid, ..Kb::default() };
                    self.view = "keyboard".into();
                }
            }
            Act::Scan => system::run(system::scan, "scan"),
            Act::Disconnect => system::run(system::disconnect, "disconnect"),
            Act::SyncTime => system::run(system::sync_time, "time"),
            Act::OpenAccountLogin => self.open_account_login(),
            Act::OpenPasswordLogin => {
                if self.login_user.is_empty() {
                    self.open_account_login(); // the username comes first
                } else {
                    self.kb = Kb { purpose: "pass", ..Kb::default() };
                    self.view = "keyboard".into();
                }
            }
        }
    }

    fn retry_now(&self) {
        if let Some(l) = &self.link {
            l.retry_now();
        }
    }

    fn open_account_login(&mut self) {
        self.kb = Kb { text: self.login_user.clone(), purpose: "user", ..Kb::default() };
        self.view = "keyboard".into();
    }

    fn open_keyboard(&mut self, index: Option<usize>) {
        let name = index.and_then(|i| self.players().get(i).map(|p| sget(p, "name"))).unwrap_or_default();
        self.kb = Kb { shift: name.is_empty(), text: name, index, purpose: "name", ..Kb::default() };
        self.player_edit = None;
        self.view = "keyboard".into();
    }

    fn player_names(&self) -> Vec<String> {
        let me = self.me();
        self.players().iter().map(|p| ui::player_label(p, &me)).collect()
    }

    fn me(&self) -> String {
        let u = self.shared.lock().user.clone();
        if u.is_empty() { "You".into() } else { u }
    }

    fn player_action(&mut self, what: &str) {
        let Some(i) = self.player_edit else { return };
        if i >= self.players().len() {
            return;
        }
        let p = self.players()[i].clone();
        match what {
            "remove" => {
                if ui::kind(&p) == "guest" && !sget(&p, "name").is_empty() {
                    self.set_recent(&sget(&p, "name"));
                }
                self.players_mut().remove(i);
                self.player_edit = None;
            }
            "first" => {
                let x = self.players_mut().remove(i);
                self.players_mut().insert(0, x);
                self.player_edit = None;
            }
            "rename" => self.open_keyboard(Some(i)),
            "level-" | "level+" => {
                let l = (ui::level(&p) + if what == "level+" { 1 } else { -1 }).clamp(1, BOT_LEVELS);
                self.players_mut()[i]["level"] = json!(l);
                self.setup.insert("bot_level".into(), json!(l));
            }
            "speed" => {
                let s = if p.get("speed").and_then(|s| s.as_str()) != Some("fast") { "fast" } else { "realistic" };
                self.players_mut()[i]["speed"] = json!(s);
                self.setup.insert("bot_speed".into(), json!(s));
            }
            _ => self.player_edit = None,
        }
    }

    fn key(&mut self, ch: &str) {
        let kb = &mut self.kb;
        let add = if kb.shift { ch.to_string() } else { ch.to_lowercase() };
        if matches!(kb.purpose, "wifi" | "user" | "pass") {
            if kb.text.chars().count() < MAX_PASSWORD + 60 {
                kb.text.push_str(&add);
            }
            kb.shift = false; // passwords: no automatic capitals; shift is for one letter, as on a phone
            return;
        }
        if kb.text.chars().count() < MAX_NAME {
            kb.text.push_str(&add);
        }
        kb.shift = ch == " " || ch == "-"; // capital after a space or hyphen
    }

    fn key_special(&mut self, what: &str) {
        let wifi_pw = self.kb.purpose == "wifi";
        let account = matches!(self.kb.purpose, "user" | "pass");
        match what {
            "del" => {
                self.kb.text.pop();
                if !wifi_pw && !account {
                    self.kb.shift = self.kb.text.is_empty() || self.kb.text.ends_with(' ') || self.kb.text.ends_with('-');
                }
            }
            "shift" => self.kb.shift = !self.kb.shift,
            "sym" => self.kb.sym = if self.kb.sym > 0 { 0 } else { 1 },
            "page" => self.kb.sym = if self.kb.sym == 1 { 2 } else { 1 },
            "cancel" => {
                self.kb.text.clear();
                self.view = if wifi_pw { "wifi" } else if account { "main" } else { "setup" }.into();
            }
            "ok" if self.kb.purpose == "user" => {
                let t = self.kb.text.trim().to_string();
                if !t.is_empty() {
                    self.login_user = t;
                    self.kb = Kb { purpose: "pass", ..Kb::default() };
                }
            }
            "ok" if self.kb.purpose == "pass" => {
                if !self.kb.text.is_empty() {
                    if let Some(l) = self.link.clone() {
                        let pw = std::mem::take(&mut self.kb.text);
                        self.view = "main".into();
                        l.password_login(self.login_user.clone(), pw);
                    }
                }
            }
            "ok" if wifi_pw => {
                if self.kb.text.chars().count() >= 8 {
                    let (ssid, pw) = (self.kb.ssid.clone(), std::mem::take(&mut self.kb.text));
                    self.view = "wifi".into();
                    system::run(move || system::connect(&ssid, Some(pw)), "connect");
                } else {
                    self.toast("A Wi-Fi password has at least 8 characters", false);
                }
            }
            "ok" => {
                let t = self.kb.text.clone();
                self.use_name(&t);
            }
            _ => {}
        }
    }

    fn use_name(&mut self, name: &str) {
        let name = name.split_whitespace().collect::<Vec<_>>().join(" ");
        if name.is_empty() {
            return;
        }
        let idx = self.kb.index;
        let taken: Vec<String> = self.player_names().iter().enumerate().filter(|(i, _)| Some(*i) != idx)
            .map(|(_, n)| n.to_lowercase()).collect();
        if taken.contains(&name.to_lowercase()) {
            self.toast("That name is already playing", false);
            return;
        }
        match idx {
            None => {
                if self.players().len() >= MAX_PLAYERS {
                    return;
                }
                self.players_mut().push(json!({"kind": "guest", "name": name}));
            }
            Some(i) => {
                if let Some(p) = self.players_mut().get_mut(i) {
                    p["name"] = json!(name);
                }
            }
        }
        self.set_recent(&name);
        self.save_setup();
        self.view = "setup".into();
    }

    fn start_match(&mut self) {
        if !self.players().iter().any(|p| ui::kind(p) != "bot") {
            self.toast("Add at least one person", false);
            return;
        }
        self.save_setup();
        self.view = "main".into();
        if self.demo.is_some() {
            self.demo = Some(DemoMatch::new(Some(self.player_names()), self.si("base") as i32, self.si("legs") as i32));
            self.toast("Game on!", true);
        } else if let Some(l) = self.link.clone() {
            let st = Value::Object(self.setup.clone());
            if self.shared.lock().status == "online" {
                l.start_match(st);
            } else {
                self.pending_start = Some(st); // still connecting at start-up: starts the moment it is there
            }
        }
    }

    fn end_match(&mut self) {
        if !self.confirm_end {
            self.confirm_end = true; // a second tap ends it
            return;
        }
        self.confirm_end = false;
        self.menu_open = false;
        if self.demo.is_some() {
            self.demo = Some(DemoMatch::new(None, 501, 2));
            self.toast("Match ended", true);
        } else if let Some(l) = &self.link {
            l.end_match();
        }
    }

    fn software_do(&mut self, what: &'static str) {
        *self.sw_asked.lock().unwrap() = (now(), what);
        if what == "install" {
            self.setup.insert("sw_update_at".into(), json!(wall()));
            self.save_setup();
        }
        let (asked, sh) = (self.sw_asked.clone(), self.shared.clone());
        std::thread::spawn(move || {
            let (msg, ok) = system::start_update(what);
            if !ok {
                asked.lock().unwrap().0 = 0.0;
                sh.say(&msg, false);
            }
        });
    }

    // --- the number wheel ----------------------------------------------------------------------------
    fn wheel_number(&self) -> i32 {
        let f = self.fix.as_ref().unwrap();
        ORDER[(py_round(f.target.unwrap_or(f.pos)) as i64).rem_euclid(20) as usize]
    }

    fn wheel_grab(&mut self, p: (i32, i32)) {
        let Some(f) = self.fix.as_mut() else { return };
        // a touch stops a spinning wheel where it is
        f.grab = Some(Grab { y: p.1, pos: f.pos, trail: vec![(now(), p.1)], moved: false, stopped: f.target.is_some() });
        f.target = None;
    }

    fn wheel_drag(&mut self, p: (i32, i32)) {
        let Some(f) = self.fix.as_mut() else { return };
        let Some(g) = f.grab.as_mut() else { return };
        g.moved = g.moved || (p.1 - g.y).abs() > 12;
        if g.moved {
            f.pos = g.pos + (g.y - p.1) as f64 / WHEEL_ROW as f64;
        }
        let t = now();
        g.trail.retain(|(tt, _)| t - tt < 0.1);
        g.trail.push((t, p.1));
    }

    fn wheel_release(&mut self, p: (i32, i32)) {
        let Some(f) = self.fix.as_mut() else { return };
        let Some(g) = f.grab.take() else { return };
        f.t = now();
        if !g.moved {
            // a tap on a number above or below the middle turns it into the middle
            let rows = if g.stopped { 0.0 } else { py_round((p.1 - WHEEL.centery()) as f64 / WHEEL_ROW as f64) };
            f.target = Some(py_round(f.pos) + rows.clamp(-3.0, 3.0));
            f.rate = 14.0;
            return;
        }
        let (t0, y0) = g.trail[0];
        let (t1, y1) = (f.t, p.1);
        let speed = if t1 - t0 > 0.01 { (y0 - y1) as f64 / WHEEL_ROW as f64 / (t1 - t0) } else { 0.0 };
        let throw = (speed * 0.3).clamp(-10.0, 10.0);
        // spins on at the speed of the finger and slows down; a slow drag just settles on the nearest number
        f.target = Some(py_round(f.pos + throw));
        f.rate = if throw.abs() > 0.5 { 1.0 / 0.3 } else { 14.0 };
    }

    fn wheel_step(&mut self, t: f64) -> bool {
        let Some(f) = self.fix.as_mut() else { return false };
        let (Some(target), None) = (f.target, f.grab.as_ref()) else { return false };
        let dt = (t - f.t).clamp(0.0, 0.1);
        f.t = t;
        let d = target - f.pos;
        if d.abs() < 0.02 {
            f.pos = target.rem_euclid(20.0);
            f.target = None;
        } else {
            f.pos += d * (1.0 - (-f.rate * dt).exp());
        }
        true
    }

    // --- drawing -----------------------------------------------------------------------------------------
    fn draw(&mut self, t: f64) {
        let mut c = std::mem::replace(&mut self.canvas, Canvas::new(1, 1));
        self.draw_on(&mut c, t);
        self.canvas = c;
    }

    fn draw_on(&mut self, c: &mut Canvas, t: f64) {
        let th = theme::t();
        let tb = std::time::Instant::now();
        ui::paint_background(c);
        if std::env::var_os("SB_TIMING").is_some() {
            log("timing", &format!("background {:.1} ms", tb.elapsed().as_secs_f64() * 1e3));
        }
        self.buttons.clear();
        let pm = self.power_msg.lock().unwrap().clone();
        if !pm.is_empty() {
            text(c, &pm, 64, th.dim, (W / 2, H / 2), "center", 0, M);
            return;
        }
        self.snap = self.shared.snapshot();
        let s = self.snap.clone();
        let mut m = s.match_state.clone();
        let (mut status, mut status_text, mut board_status) = (s.status.clone(), s.status_text.clone(), s.board_status.clone());
        if let Some(d) = &self.demo {
            m = Some(d.state());
            status = "online".into();
            status_text = "Demo".into();
            board_status = "Throw".into();
        } else if m.is_some() && s.match_ended_at > 0.0 && t - s.match_ended_at > KEEP_FINISHED {
            let ended = s.match_ended_at;
            self.shared.set(|x| {
                if x.match_ended_at == ended {
                    x.match_state = None;
                    x.match_ended_at = 0.0;
                    x.match_rev += 1;
                }
            });
            m = None;
        }
        self.assumed = false;
        if self.link.is_some() && self.demo.is_none() && matches!(status.as_str(), "starting" | "connecting" | "offline")
            && t < self.assume_until {
            status = "online".into(); // looks ready while it connects
            self.assumed = true;
        }
        let starting = s.starting || self.pending_start.is_some();
        self.match_running = m.is_some();
        self.in_match_view = false;
        if status != "login" {
            self.login_hidden = false; // next time sign-in is needed, it shows again
        }
        let user = s.user.clone();
        let me = if user.is_empty() { "You".to_string() } else { user.clone() };
        let v = self.view.clone();
        if status == "login" && s.login.is_some() && self.demo.is_none() && !self.login_hidden
            && !matches!(v.as_str(), "keyboard" | "settings" | "wifi" | "software" | "energy") {
            let l = s.login.clone().unwrap();
            self.draw_login(c, &l.link, &l.code, s.signed_out);
        } else if v == "setup" {
            self.draw_setup(c, &me, starting);
        } else if v == "keyboard" {
            self.draw_keyboard(c);
        } else if v == "rules" {
            self.draw_rules(c);
        } else if v == "boards" {
            self.draw_boards(c);
        } else if v == "settings" {
            self.draw_settings(c, &user, &status);
        } else if v == "wifi" {
            self.draw_wifi(c);
        } else if v == "software" {
            self.draw_software(c);
        } else if v == "energy" {
            self.draw_energy(c);
        } else if starting {
            text(c, "Starting the match ...", 60, th.text, (W / 2, H / 2 - 50), "center", 0, M);
            ui::spinner(c, (W / 2, H / 2 + 60), 34, t);
        } else if let Some(mm) = &m {
            self.in_match_view = true;
            self.takeout = board_status.to_lowercase().contains("takeout");
            let view = model::build_view(mm);
            self.draw_match(c, &view, &status, t);
        } else {
            self.draw_idle(c, &status, &status_text, &user);
            if status == "online" && !self.assumed && self.demo.is_none() {
                self.save_start_picture(&status, &status_text, &user);
            }
        }
        if !self.in_match_view {
            self.fix = None;
        }
        if !(self.menu_open && self.match_running) {
            self.confirm_end = false;
        }
        if self.view == "setup" && self.player_edit.is_some() {
            self.draw_player_popup(c, &me);
        }
        if self.menu_open {
            self.draw_menu(c);
        }
        // Only problems get a bubble; in Settings a good result too (Wi-Fi connected, time synced).
        if let Some((msg, ok, at)) = &s.toast {
            if t - at < 2.5 && (!ok || matches!(self.view.as_str(), "settings" | "wifi" | "software")) {
                self.draw_toast(c, msg, *ok);
            }
        }
    }

    /// Keep the start screen picture (shown by the boot) like the start screen: written only when it changed.
    fn save_start_picture(&mut self, status: &str, status_text: &str, user: &str) {
        if !on_pi() || self.fb.is_none() || self.pressed.is_some() || self.menu_open {
            return;
        }
        let th = theme::t();
        let av = self.avatar_key();
        let key = format!("{}|{}|{}|{}|{}|{}|{}|{:?}", th.name, th.mode, lang::current(), user, self.snap.board_name,
                          av, Value::Object(self.setup.clone()), self.cfg.get("rotate"));
        if key == self.start_picture_key {
            return;
        }
        self.start_picture_key = key;
        let saved = std::mem::take(&mut self.buttons);
        let mut pic = Canvas::new(W, H);
        self.picture_only = true;
        ui::paint_background(&mut pic);
        self.draw_idle(&mut pic, status, status_text, user);
        self.picture_only = false;
        self.buttons = saved;
        let mut bgr = pic.to_bgr();
        if self.rotated() {
            rotate_bgr(&mut bgr);
        }
        let data = self.fb.as_ref().unwrap().raw_bytes(&bgr);
        let path = self.start_picture();
        if std::fs::read(&path).is_ok_and(|old| old == data) {
            return;
        }
        let tmp = path.with_extension("bgr.tmp");
        let r = (|| -> std::io::Result<()> {
            use std::io::Write;
            let mut f = std::fs::File::create(&tmp)?;
            f.write_all(&data)?;
            f.sync_all()?;
            std::fs::rename(&tmp, &path)
        })();
        match r {
            Ok(()) => log("scoreboard", "Start screen picture saved for the next boot"),
            Err(e) => log("scoreboard", &format!("Start screen picture not saved: {e}")),
        }
    }

    fn draw_menu(&mut self, c: &mut Canvas) {
        let th = theme::t();
        ui::shade(c, 170);
        let mut items: Vec<(&str, Act, Rgb)> = vec![];
        if self.match_running {
            items.push((if self.confirm_end { "Tap again to END the match" } else { "End match" }, Act::EndMatch,
                        if self.confirm_end { BUST_BG } else { th.btn }));
        } else {
            items.push(("New match", Act::MenuNewMatch, th.btn));
        }
        if self.snap.boards.len() > 1 && self.demo.is_none() {
            items.push(("Choose board", Act::OpenBoards, th.btn));
        }
        items.push(("Sign out / other account", Act::SignOut, th.btn));
        if !on_pi() {
            items.push(("Quit", Act::Quit, th.btn));
        }
        let bx = Rect::new(W - 420, 56, 408, 14 + 70 * items.len() as i32);
        card(c, bx, 16);
        for (i, (label, act, color)) in items.into_iter().enumerate() {
            let b = Button::new(Rect::new(bx.x + 14, bx.y + 14 + i as i32 * 70, bx.w - 28, 60), label, act).color(color).size(34);
            self.push(c, b);
        }
    }

    fn draw_toast(&mut self, c: &mut Canvas, msg: &str, ok: bool) {
        let w = (W - 80).min(gfx::text_size(msg, 36, M).0 + 60);
        let r = Rect::anchored(w, 60, (W / 2, BUTTONS_Y - 40), "center");
        c.round_rect(if ok { (7, 120, 75) } else { BUST_BG }, r, 30, 0);
        text(c, msg, 36, ON_DARK, r.center(), "center", w - 30, M);
    }

    fn first_to(&self) -> String {
        if self.ss("mode") == "sets" {
            let n = self.si("sets");
            format!("First to {n} set{}", if n > 1 { "s" } else { "" })
        } else {
            let n = self.si("legs");
            format!("First to {n} leg{}", if n > 1 { "s" } else { "" })
        }
    }

    /// Start screen: a big New match card, the time, and who / which board / connection.
    fn draw_idle(&mut self, c: &mut Canvas, status: &str, status_text: &str, user: &str) {
        let th = theme::t();
        let (mut status, mut status_text) = (status.to_string(), status_text.to_string());
        if status == "offline" && now() - self.started_at < 60.0 && matches!(wifi::state().0, "none" | "unknown") {
            status = "connecting".into();
            status_text = "Waiting for the network".into();
        }
        let online = status == "online";
        let hero = Rect::new(16, 16, 616, 568);
        if online {
            crate::boot::timed("hero", || ui::hero(c, hero, 22));
        } else {
            card(c, hero, 22);
        }
        let sub = if online { th.hero_sub } else { th.faint };
        let x = hero.x + 36;
        let tag = Rect::new(x, hero.y + 34, 84, 40);
        c.round_rect(if online { mix(th.hero_grad.0, (255, 255, 255), 0.16) } else { th.btn }, tag, 20, 0);
        text(c, "X01", 28, if online { ON_DARK } else { th.dim }, tag.center(), "center", 0, SB);
        crate::boot::timed("first text", || text(c, "New match", 118, if online { ON_DARK } else { th.faint }, (x - 4, hero.y + 92), "topleft", hero.w - 72, B));
        let line = format!("{}  ·  {} out  ·  {}", self.si("base"), self.ss("out"), self.first_to());
        text(c, &line, 34, sub, (x, hero.y + 214), "topleft", hero.w - 72, M);
        let me = if user.is_empty() { "You" } else { user };
        let mut people = self.players().iter().map(|p| lang::tr(&ui::player_label(p, me))).collect::<Vec<_>>().join(", ");
        if people.is_empty() {
            people = "No players yet".into();
        }
        text(c, &people, 30, sub, (x, hero.y + 256), "topleft", hero.w - 72, M);
        if online {
            let gear_x = hero.right() - 36 - 84;
            let (on_card, on_card_text) = ((248, 250, 255), th.on_card_text);
            let whole = Button::new(hero, "", Act::OpenSetup);
            self.buttons.push(whole.clone()); // the whole card opens the players
            let go = Button::new(Rect::new(x, hero.bottom() - 176, gear_x - 16 - x, 84), "Start", Act::OpenSetup)
                .color(on_card).fg(on_card_text).size(46);
            let gear = Button::new(Rect::new(gear_x, hero.bottom() - 176, 84, 84), "", Act::OpenRules).color(on_card);
            self.buttons.push(go.clone());
            self.buttons.push(gear.clone());
            go.draw(c, self.is_pressed(&go) || self.is_pressed(&whole));
            gear.draw(c, self.is_pressed(&gear));
            gear_icon_on(c, &gear, on_card_text, if self.is_pressed(&gear) { th.btn_down } else { gear.color });
            text(c, "Other games: start them on your phone - this screen follows along.", 26, sub,
                 (x, hero.bottom() - 50), "topleft", hero.w - 72, M);
        } else {
            text(c, "Connect to Autodarts to start a match", 32, th.dim, (x, hero.bottom() - 120), "topleft", hero.w - 72, M);
        }

        // The time
        let right = Rect::new(648, 16, W - 648 - 16, 0);
        let clock = Rect::new(right.x, right.y, right.w, 252);
        card(c, clock, 22);
        if !self.picture_only {
            let tm = local_now();
            if let Some(d) = crate::boot::timed("clock digits", || gfx::big_number(&tm.format("%H:%M").to_string(), clock.w - 56, 112, th.text, 1.0, D)) {
                let r = Rect::anchored(d.width() as i32, d.height() as i32, (clock.centerx(), clock.y + 66), "midtop");
                c.blit(&d, r.x, r.y);
            }
            text(c, &tm.format("%A, %d %B").to_string(), 30, th.dim, (clock.centerx(), clock.bottom() - 36), "center", clock.w - 30, M);
        }

        // Account and board, or what is wrong and what to do
        let cd = Rect::new(right.x, clock.bottom() + 16, right.w, hero.bottom() - clock.bottom() - 16);
        card(c, cd, 22);
        let cx = cd.x + 24;
        if online {
            if self.assumed && !self.picture_only {
                c.circle(th.faint, ((cd.right() - 30) as f32, (cd.y + 28) as f32), 6.0);
            } else if wifi::state().0 == "none" {
                ui::no_signal_icon(c, (cd.right() - 40, cd.y + 36));
            }
            crate::boot::timed("avatar", || self.draw_avatar(c, (cd.centerx(), cd.y + 82), 46, user));
            text(c, if user.is_empty() { "Signed in" } else { user }, 44, th.text, (cd.centerx(), cd.y + 166), "center", cd.w - 40, M);
            let whole = Button::new(cd, "", Act::OpenSettings);
            self.buttons.push(whole.clone());
            let menu = Button::new(Rect::new(cx, cd.bottom() - 80, cd.w - 48, 60), "Settings", Act::OpenSettings).size(34);
            self.buttons.push(menu.clone());
            menu.draw(c, self.is_pressed(&menu) || self.is_pressed(&whole));
            return;
        }
        let mut settings = Button::new(Rect::new(cx, cd.bottom() - 80, cd.w - 48, 60), "Settings", Act::OpenSettings).size(34);
        if status == "login" {
            text(c, "Not signed in", 38, th.amber, (cx, cd.y + 30), "topleft", cd.w - 48, M);
            text(c, "Sign in to start matches", 26, th.dim, (cx, cd.y + 76), "topleft", cd.w - 48, M);
            let b = Button::new(Rect::new(cx, cd.y + 124, cd.w - 48, 66), "Sign in", Act::ShowLogin)
                .color(th.primary).fg(th.primary_on).size(36);
            self.push(c, b);
            self.push(c, settings);
            return;
        }
        let head = if status == "offline" { "No connection" } else { "Connecting ..." };
        let mut hx = cx;
        if status == "offline" {
            ui::no_signal_icon(c, (cx + 20, cd.y + 46));
            hx = cx + 56;
        }
        text(c, head, 38, if status == "offline" { th.red } else { th.amber }, (hx, cd.y + 30), "topleft", cd.right() - 24 - hx, M);
        let sub2 = if status == "offline" { "Check the network or try again".to_string() }
                   else if status_text.is_empty() { "Please wait".into() } else { status_text };
        text(c, &sub2, 26, th.dim, (cx, cd.y + 76), "topleft", cd.w - 48, M);
        let b = Button::new(Rect::new(cx, cd.y + 124, cd.w - 48, 66), "Try again", Act::RetryNow)
            .color(th.primary).fg(th.primary_on).size(36);
        self.push(c, b);
        let half = (cd.w - 48 - 12) / 2;
        let sure = self.confirm == "signinagain";
        let b2 = Button::new(Rect::new(cx, cd.bottom() - 80, half, 60), if sure { "Tap again" } else { "Sign in again" },
                             Act::TapTwice("signinagain", Box::new(Act::SignInAgain)))
            .color(if sure { BUST_BG } else { th.btn }).size(30);
        settings.rect = Rect::new(cx + half + 12, cd.bottom() - 80, half, 60);
        self.push(c, b2);
        self.push(c, settings);
    }

    fn draw_avatar(&mut self, c: &mut Canvas, center: (i32, i32), r: i32, user: &str) {
        let th = theme::t();
        let data = self.snap.avatar.clone();
        let mut drawn = false;
        if let Some(d) = data {
            let ptr = Arc::as_ptr(&d) as usize;
            if !self.avatar_cache.as_ref().is_some_and(|(p, rr, _)| *p == ptr && *rr == r) {
                let pic = gfx::decode_image(&d).and_then(|img| gfx::round_picture(&img, 2 * r));
                if pic.is_none() {
                    log("scoreboard", "Profile picture not usable");
                }
                self.avatar_cache = Some((ptr, r, pic));
            }
            if let Some((_, _, Some(p))) = &self.avatar_cache {
                c.blit(p, center.0 - r, center.1 - r);
                drawn = true;
            }
        }
        if !drawn {
            c.circle(th.select, (center.0 as f32, center.1 as f32), r as f32);
            let first: String = user.chars().next().map(|ch| ch.to_uppercase().collect()).unwrap_or("?".into());
            gfx::text_raw(c, &first, (r as f64 * 1.3) as i32, ui::readable(th.select), (center.0, center.1 + 3), "center", None, M);
        }
    }

    fn initial_badge(&self, c: &mut Canvas, center: (i32, i32), r: i32, name: &str, color: Rgb) {
        c.circle(color, (center.0 as f32, center.1 as f32), r as f32);
        let first: String = name.chars().next().map(|ch| ch.to_uppercase().collect()).unwrap_or("?".into());
        gfx::text_raw(c, &first, (r as f64 * 1.2) as i32, ui::readable(color), (center.0, center.1 + 2), "center", None, M);
    }

    fn back_button(&mut self, c: &mut Canvas, back: Act) {
        let th = theme::t();
        let b = self.add_button(c, Rect::new(16, 12, 150, 56), "", back, None, None, 32);
        ui::key_icon(c, "chev", (b.rect.x + 34, b.rect.centery()), th.text, false);
        text(c, "Back", 34, th.text, (b.rect.x + 56, b.rect.centery()), "midleft", 84, SB);
    }

    fn screen_title(&mut self, c: &mut Canvas, title: &str, back: Act) {
        self.back_button(c, back);
        text(c, title, 46, theme::t().text, (190, 40), "midleft", 0, B);
    }

    // --- players --------------------------------------------------------------------------------------
    /// Who plays: the line-up on the left (tap to edit), adding on the right, Start match below.
    fn draw_setup(&mut self, c: &mut Canvas, me: &str, starting: bool) {
        let th = theme::t();
        let players = self.players();
        self.screen_title(c, "Players", Act::CloseView);
        let pill = Rect::anchored(96, 40, (340, 40), "midleft");
        card(c, pill, 20);
        gfx::text_raw(c, &format!("{} / {}", players.len(), MAX_PLAYERS), 28, th.dim, pill.center(), "center", None, M);

        let left = Rect::new(16, 84, 520, 372);
        card(c, left, 22);
        text(c, "In this match", 28, th.dim, (left.x + 24, left.y + 18), "topleft", 0, M);
        if players.is_empty() {
            text(c, "Add players on the right", 32, th.faint, left.center(), "center", 0, M);
        }
        let (rh, gap) = (if players.len() <= 5 { 50 } else { 44 }, 6);
        for (k, p) in players.iter().enumerate() {
            let r = Rect::new(left.x + 12, left.y + 56 + k as i32 * (rh + gap), left.w - 24, rh);
            let b = Button::new(r, "", Act::EditPlayer(k));
            c.round_rect(if self.is_pressed(&b) { th.btn_down } else { th.btn }, r, 14, 0);
            self.buttons.push(b);
            gfx::text_raw(c, &(k + 1).to_string(), 26, th.faint, (r.x + 22, r.centery()), "center", None, M);
            let av = (r.x + 66, r.centery());
            let mut name = ui::player_label(p, me);
            let tag = match ui::kind(p) {
                "me" => {
                    self.draw_avatar(c, av, 19, me);
                    "You".to_string()
                }
                "bot" => {
                    self.initial_badge(c, av, 19, "B", BOT_BG);
                    name = format!("{} {}", lang::tr("Bot"), ui::level(p));
                    format!("{}  ·  Ø {}{}", lang::tr("Bot"), ui::bot_average(ui::level(p)),
                            if p.get("speed").and_then(|s| s.as_str()) == Some("fast") { "  ·  fast" } else { "" })
                }
                _ => {
                    self.initial_badge(c, av, 19, &name, (77, 82, 93));
                    "Guest".to_string()
                }
            };
            text(c, &name, 34, th.text, (r.x + 98, r.centery() + 1), "midleft", r.w - 300, M);
            text(c, &tag, 24, th.dim, (r.right() - 18, r.centery() + 1), "midright", 190, M);
        }

        let right = Rect::new(left.right() + 16, 84, W - left.right() - 32, 372);
        card(c, right, 22);
        text(c, "Add", 28, th.dim, (right.x + 24, right.y + 18), "topleft", 0, M);
        if players.len() >= MAX_PLAYERS {
            let s = format!("{}  ({} {})", lang::tr("Full"), MAX_PLAYERS, lang::tr("players"));
            text(c, &s, 32, th.faint, right.center(), "center", 0, M);
        } else {
            let bw = (right.w - 48 - 12) / 2;
            let new = self.add_button(c, Rect::new(right.x + 24, right.y + 56, bw, 64), "+ New player", Act::NewPlayer,
                                      Some(th.select), Some(th.text), 32);
            self.add_button(c, Rect::new(new.rect.right() + 12, right.y + 56, bw, 64), "+ Bot", Act::AddBot,
                            Some(BOT_BG), Some(th.text), 32);
            let mut y = right.y + 140;
            let names: Vec<String> = self.player_names().iter().map(|n| n.to_lowercase()).collect();
            let mut chips: Vec<Option<String>> = self.recent().into_iter().filter(|n| !names.contains(&n.to_lowercase()))
                .map(Some).collect();
            if !players.iter().any(|p| ui::kind(p) == "me") {
                chips.insert(0, None); // yourself, if you took yourself out
            }
            if !chips.is_empty() {
                text(c, "Recent", 24, th.faint, (right.x + 24, y), "topleft", 0, M);
                y += 32;
            }
            let (mut x, chh) = (right.x + 24, 54);
            for n in chips {
                let label = match &n { None => if me.is_empty() { "Me".to_string() } else { me.to_string() }, Some(s) => s.clone() };
                let cw = (right.w - 48).min(ui::font_w(&label, 30) + 76);
                if x + cw > right.right() - 24 {
                    x = right.x + 24;
                    y += chh + 10;
                }
                if y + chh > right.bottom() - 16 {
                    break;
                }
                let r = Rect::new(x, y, cw, chh);
                let b = Button::new(r, "", match &n { None => Act::AddMe, Some(s) => Act::AddRecent(s.clone()) });
                c.round_rect(if self.is_pressed(&b) { th.btn_down } else { th.btn }, r, chh / 2, 0);
                self.buttons.push(b);
                match &n {
                    None => self.draw_avatar(c, (r.x + 27, r.centery()), 18, me),
                    Some(s) => self.initial_badge(c, (r.x + 27, r.centery()), 18, s, (77, 82, 93)),
                }
                gfx::text_raw(c, &label, 30, th.text, (r.x + 54, r.centery() + 1), "midleft", Some(cw - 66), M);
                x += cw + 10;
            }
        }

        let y = 472;
        let ok = !players.is_empty() && !starting;
        let has = !players.is_empty();
        let go = Button::new(Rect::new(16, y, W - 32, H - y - 16), if starting { "Starting ..." } else { "Start match" },
                             if ok { Act::StartMatch } else { Act::Nothing })
            .color(if has { th.primary } else { th.btn }).fg(if has { th.primary_on } else { th.faint }).size(54);
        self.push(c, go);
    }

    fn draw_player_popup(&mut self, c: &mut Canvas, me: &str) {
        let th = theme::t();
        let Some(i) = self.player_edit else { return };
        let players = self.players();
        let Some(p) = players.get(i).cloned() else {
            self.player_edit = None;
            return;
        };
        ui::shade(c, 170);
        let k = ui::kind(&p).to_string();
        let rows_n = (if i > 0 { 1 } else { 0 }) + 1 + (if k == "guest" { 1 } else { 0 });
        let height = 100 + (if k == "bot" { 166 } else { 0 }) + rows_n * 78 + 96;
        let bx = Rect::new(W / 2 - 300, (H - height) / 2, 600, height);
        card(c, bx, 18);
        let title = if k != "bot" { ui::player_label(&p, me) } else { format!("Bot  ·  average {}", ui::bot_average(ui::level(&p))) };
        text(c, &title, 44, th.text, (bx.centerx(), bx.y + 44), "center", bx.w - 40, B);
        let mut rows: Vec<(&str, Act, Rgb)> = vec![];
        let y_btn;
        if k == "bot" {
            let y = bx.y + 92;
            text(c, "Level", 34, th.dim, (bx.x + 30, y + 35), "midleft", 0, M);
            let minus = Button::new(Rect::new(bx.x + 150, y, 80, 70), "-", Act::PlayerAction("level-")).size(56);
            c.round_rect(th.bg, Rect::new(bx.x + 238, y, 150, 70), 14, 0);
            gfx::text_raw(c, &ui::level(&p).to_string(), 48, th.text, (bx.x + 313, y + 35), "center", None, M);
            let plus = Button::new(Rect::new(bx.x + 396, y, 80, 70), "+", Act::PlayerAction("level+")).size(56);
            let fast = p.get("speed").and_then(|s| s.as_str()) == Some("fast");
            let speed = Button::new(Rect::new(bx.x + 150, y + 82, 326, 64), if fast { "Fast throws" } else { "Realistic speed" },
                                    Act::PlayerAction("speed")).size(34);
            text(c, "Speed", 34, th.dim, (bx.x + 30, y + 82 + 32), "midleft", 0, M);
            for b in [minus, plus, speed] {
                self.push(c, b);
            }
            y_btn = y + 166;
        } else {
            y_btn = bx.y + 100;
            if k == "guest" {
                rows.push(("Change name", Act::PlayerAction("rename"), th.btn));
            }
        }
        if i > 0 {
            rows.push(("Throws first", Act::PlayerAction("first"), th.btn));
        }
        rows.push(("Remove", Act::PlayerAction("remove"), BUST_BG));
        for (n, (label, act, color)) in rows.into_iter().enumerate() {
            let b = Button::new(Rect::new(bx.x + 30, y_btn + n as i32 * 78, bx.w - 60, 66), label, act).color(color).size(38);
            self.push(c, b);
        }
        let done = Button::new(Rect::new(bx.x + 30, bx.bottom() - 82, bx.w - 60, 64), "Done", Act::PlayerAction("close"))
            .color(th.primary).fg(th.primary_on).size(38);
        self.push(c, done);
    }

    // --- keyboard -------------------------------------------------------------------------------------
    fn draw_keyboard(&mut self, c: &mut Canvas) {
        let th = theme::t();
        let wifi_pw = self.kb.purpose == "wifi";
        let purpose = self.kb.purpose;
        self.add_button(c, Rect::new(16, 12, 150, 56), "Cancel", Act::KeySpecial("cancel"), None, None, 34);
        let title = if wifi_pw { format!("{} {}", lang::tr("Password for"), self.kb.ssid) }
            else if purpose == "user" { "Autodarts username or email".into() }
            else if purpose == "pass" { format!("{} {}", lang::tr("Password for"), self.login_user) }
            else if self.kb.index.is_none() { "Player name".into() } else { "Change name".into() };
        text(c, &title, 40, th.text, (190, 40), "midleft", W - 210, M);
        let field = Rect::new(16, 84, W - 32, 76);
        card(c, field, 14);
        c.round_rect(th.edge_active, field, 14, 3);
        let mut shown = self.kb.text.clone();
        if purpose == "pass" && !shown.is_empty() {
            // hidden, except the last character to check what was typed
            let n = shown.chars().count();
            let last = shown.chars().last().unwrap();
            shown = "•".repeat(n - 1) + &last.to_string();
        }
        shown.push('|');
        gfx::text_raw(c, &shown, 50, th.text, (field.x + 20, field.centery()), "midleft", Some(field.w - 40), M);

        // Names used before, one tap each
        if !(wifi_pw || purpose == "user" || purpose == "pass") {
            let used: Vec<String> = self.player_names().iter().map(|n| n.to_lowercase()).collect();
            let mut x = 16;
            for name in self.recent().into_iter().filter(|r| !used.contains(&r.to_lowercase())) {
                let w = ui::font_w(&name, 32) + 44;
                if x + w > W - 16 {
                    break;
                }
                let b = Button::new(Rect::new(x, 178, w, 54), &name, Act::UseName(name.clone())).color(th.panel).size(32);
                self.push(c, b);
                x += w + 10;
            }
        }
        self.draw_keys(c, wifi_pw);
    }

    fn key_btn(&mut self, c: &mut Canvas, r: Rect, label: &str, act: Act, color: Rgb, fg: Rgb, size: i32) -> Button {
        let th = theme::t();
        let b = Button::new(r, label, act).color(color).fg(fg).size(size);
        c.round_rect(if self.is_pressed(&b) { th.btn_down } else { color }, r, 10, 0);
        if !label.is_empty() {
            gfx::text_raw(c, label, size, fg, r.center(), "center", Some(r.w - 8), M);
        }
        self.buttons.push(b.clone());
        b
    }

    /// The keys, Gboard-like: three rows, then ?123 / comma / space / dot / tick. A pressed key shows
    /// its character bigger above the finger.
    fn draw_keys(&mut self, c: &mut Canvas, wifi_pw: bool) {
        let th = theme::t();
        let top = 288;
        c.rect(th.kb_bg, Rect::new(0, top, W, H - top));
        let sym = self.kb.sym;
        let rows = [KB_LETTERS, KB_SYMBOLS, KB_SYMBOLS2][sym.min(2) as usize];
        let (g, kh) = (6, 64);
        let kw = (W - 16 - 10 * g) / 11;
        let y0 = top + 10;
        let mut bubble: Option<(Rect, String)> = None;
        let shift = self.kb.shift;
        let label_of = |ch: char| if shift && sym == 0 { ch.to_uppercase().collect::<String>() } else { ch.to_string() };
        let send_of = |ch: char| if sym == 0 { ch.to_uppercase().collect::<String>() } else { ch.to_string() };
        for (r, row) in rows[..2].iter().enumerate() {
            let n = row.chars().count() as i32;
            let x0 = (W - (n * (kw + g) - g)) / 2;
            for (i, ch) in row.chars().enumerate() {
                let label = label_of(ch);
                let b = self.key_btn(c, Rect::new(x0 + i as i32 * (kw + g), y0 + r as i32 * (kh + g), kw, kh), &label,
                                     Act::Key(send_of(ch)), th.key, th.text, 38);
                if self.is_pressed(&b) {
                    bubble = Some((b.rect, label));
                }
            }
        }
        // third row: shift (or the symbol page switch), letters, backspace
        let y = y0 + 2 * (kh + g);
        let row = rows[2];
        let wide = (kw as f64 * 1.5) as i32;
        let total = 2 * wide + row.chars().count() as i32 * (kw + g) + g;
        let mut x = (W - total) / 2;
        if sym > 0 {
            self.key_btn(c, Rect::new(x, y, wide, kh), if sym == 1 { "1/2" } else { "2/2" }, Act::KeySpecial("page"),
                         th.key_dark, th.text, 30);
        } else {
            let b = self.key_btn(c, Rect::new(x, y, wide, kh), "", Act::KeySpecial("shift"),
                                 if shift { th.text } else { th.key_dark }, th.text, 38);
            ui::key_icon(c, "shift", b.rect.center(), if shift { th.kb_bg } else { th.text }, shift);
        }
        x += wide + g;
        for ch in row.chars() {
            let label = label_of(ch);
            let b = self.key_btn(c, Rect::new(x, y, kw, kh), &label, Act::Key(send_of(ch)), th.key, th.text, 38);
            if self.is_pressed(&b) {
                bubble = Some((b.rect, label));
            }
            x += kw + g;
        }
        let b = self.key_btn(c, Rect::new(x, y, wide, kh), "", Act::KeySpecial("del"), th.key_dark, th.text, 38);
        ui::key_icon(c, "back", b.rect.center(), th.text, false);

        // bottom row
        let y = y + kh + g;
        let purpose = self.kb.purpose;
        let small = if purpose == "user" { "@" } else if wifi_pw || purpose == "pass" { "," } else { "-" };
        let ready = if wifi_pw { self.kb.text.chars().count() >= 8 } else { !self.kb.text.trim().is_empty() };
        let mut x = 8;
        self.key_btn(c, Rect::new(x, y, wide, kh), if sym > 0 { "ABC" } else { "?123" }, Act::KeySpecial("sym"), th.key_dark, th.text, 30);
        x += wide + g;
        let b = self.key_btn(c, Rect::new(x, y, kw, kh), small, Act::Key(small.into()), th.key, th.text, 38);
        if self.is_pressed(&b) {
            bubble = Some((b.rect, small.into()));
        }
        x += kw + g;
        let space_w = W - 8 - x - (kw + g) - (wide + g);
        self.key_btn(c, Rect::new(x, y, space_w, kh), "", Act::Key(" ".into()), th.key, th.text, 38);
        x += space_w + g;
        let b = self.key_btn(c, Rect::new(x, y, kw, kh), ".", Act::Key(".".into()), th.key, th.text, 38);
        if self.is_pressed(&b) {
            bubble = Some((b.rect, ".".into()));
        }
        x += kw + g;
        let ok = Button::new(Rect::new(x, y, wide, kh), "", Act::KeySpecial("ok"));
        c.round_rect(if self.is_pressed(&ok) { th.btn_down } else if ready { th.select } else { th.key_dark }, ok.rect, kh / 2, 0);
        ui::key_icon(c, "ok", ok.rect.center(), if ready { th.text } else { th.dim }, false);
        self.buttons.push(ok);

        if let Some((r, label)) = bubble {
            // the pressed character, big, above the key
            let mut pop = Rect::anchored(r.w + 20, 96, (r.centerx(), r.y - 4), "midbottom");
            pop.x = pop.x.clamp(0, W - pop.w);
            pop.y = pop.y.clamp(0, H - pop.h);
            c.round_rect(th.key_pop, pop, 14, 0);
            gfx::text_raw(c, &label, 64, th.text, pop.center(), "center", None, M);
        }
    }

    // --- match settings ----------------------------------------------------------------------------------
    #[allow(clippy::too_many_arguments)]
    fn choice_row(&mut self, c: &mut Canvas, y: i32, label: &str, key: &str, options: &[(String, Value)], x0: i32, w: i32, h: i32,
                  size: i32) {
        let th = theme::t();
        text(c, label, 36, th.dim, (24, y + h / 2), "midleft", x0 - 34, M);
        for (i, (shown, value)) in options.iter().enumerate() {
            let on = self.setup.get(key) == Some(value);
            let b = Button::new(Rect::new(x0 + i as i32 * (w + 10), y, w, h), shown, Act::SetOption(key.into(), value.clone()))
                .color(if on { th.select } else { th.btn }).fg(if on { th.text } else { th.dim }).size(size);
            self.push(c, b);
        }
    }

    /// [-] value [+] ; returns the x after it.
    #[allow(clippy::too_many_arguments)]
    fn counter(&mut self, c: &mut Canvas, x: i32, y: i32, key: &str, top: i64, unit: &str, value_w: i32, h: i32) -> i32 {
        let th = theme::t();
        let n = self.si(key);
        let minus = Button::new(Rect::new(x, y, 74, h), "-", Act::Step(key.into(), -1, top)).size(56)
            .fg(if n > 1 { th.text } else { th.faint });
        card(c, Rect::new(x + 80, y, value_w, h), 14);
        text(c, &format!("{n} {unit}{}", if n != 1 { "s" } else { "" }), 40, th.text, (x + 80 + value_w / 2, y + h / 2),
             "center", value_w - 10, M);
        let plus = Button::new(Rect::new(x + 86 + value_w, y, 74, h), "+", Act::Step(key.into(), 1, top)).size(56)
            .fg(if n < top { th.text } else { th.faint });
        self.push(c, minus);
        self.push(c, plus);
        x + 160 + value_w
    }

    /// All match options on one screen (opened with the gear).
    fn draw_rules(&mut self, c: &mut Canvas) {
        let th = theme::t();
        self.screen_title(c, "Match settings  ·  X01", Act::CloseRules);
        let (h, step) = (62, 72);
        let mut y = 84;
        let nums = |v: &[i64]| v.iter().map(|n| (n.to_string(), json!(n))).collect::<Vec<_>>();
        let strs = |v: &[(&str, &str)]| v.iter().map(|(a, b)| (a.to_string(), json!(b))).collect::<Vec<_>>();
        self.choice_row(c, y, "Score", "base", &nums(&[121, 170, 301, 501, 701, 901]), 200, 124, h, 40);
        y += step;
        text(c, "First to", 36, th.dim, (24, y + h / 2), "midleft", 0, M);
        let toggle = if self.ss("mode") == "sets" {
            let x = self.counter(c, 200, y, "sets", MAX_SETS, "set", 124, h);
            text(c, "of", 32, th.dim, (x + 14, y + h / 2), "midleft", 0, M);
            self.counter(c, x + 50, y, "legs", MAX_LEGS, "leg", 124, h);
            Button::new(Rect::new(W - 110, y, 98, h), "Sets", Act::SetOption("mode".into(), json!("legs"))).color(th.select).size(34)
        } else {
            self.counter(c, 200, y, "legs", MAX_LEGS, "leg", 170, h);
            Button::new(Rect::new(W - 230, y, 218, h), "+ Sets", Act::SetOption("mode".into(), json!("sets")))
                .color(th.bg).fg(th.dim).size(34)
        };
        self.push(c, toggle);
        let modes = strs(&[("Straight", "Straight"), ("Double", "Double"), ("Master", "Master")]);
        let rows: [(&str, &str, Vec<(String, Value)>, i32); 5] = [
            ("In", "in", modes.clone(), 200),
            ("Out", "out", modes, 200),
            ("Bull-off", "bulloff", strs(&[("None", "Off"), ("Normal", "Normal"), ("PDC", "Official")]), 200),
            ("Bull", "bull", strs(&[("25 / 50", "25/50"), ("50 / 50", "50/50")]), 200),
            ("Max rounds", "rounds", nums(&[15, 20, 50, 80]), 145),
        ];
        for (label, key, options, w) in rows {
            y += step;
            self.choice_row(c, y, label, key, &options, 200, w, h, 40);
        }
    }

    fn draw_boards(&mut self, c: &mut Canvas) {
        let th = theme::t();
        text(c, "Which board is this?", 40, th.text, (24, HEADER_H / 2 + 2), "midleft", 0, M);
        let (boards, current) = (self.snap.boards.clone(), self.snap.board_id.clone());
        for (i, bd) in boards.iter().take(5).enumerate() {
            let on = bd.id == current;
            let label = format!("{}{}", bd.name, if on { "   (in use)" } else { "" });
            let b = Button::new(Rect::new(40, 70 + i as i32 * 86, W - 80, 74), &label, Act::PickBoard(bd.id.clone()))
                .color(if on { th.select } else { th.btn }).size(40);
            self.push(c, b);
        }
        let back = Button::new(Rect::new(40, H - 84, 300, 72), "Back", Act::CloseView).size(40);
        self.push(c, back);
    }

    // --- settings -------------------------------------------------------------------------------------
    fn settings_card(&self, c: &mut Canvas, r: Rect, title: &str) -> i32 {
        card(c, r, 22);
        text(c, title, 28, theme::t().dim, (r.x + 24, r.y + 20), "topleft", 0, M);
        r.x + 24
    }

    /// Settings, top right: the look in use; each tap switches to the next one.
    fn look_button(&mut self, c: &mut Canvas) {
        let th = theme::t();
        let names: Vec<&str> = THEME_NAMES.iter().map(|n| n.0).collect();
        let cur = names.iter().position(|n| *n == th.name).unwrap_or(0);
        let b = self.add_button(c, Rect::new(W - 316, 12, 300, 56), "", Act::SetLook(names[(cur + 1) % names.len()].into()),
                                None, None, 32);
        text(c, "Look", 30, th.dim, (b.rect.x + 20, b.rect.centery()), "midleft", 0, M);
        for (i, name) in names.iter().enumerate() {
            let p = ((b.rect.x + 104 + i as i32 * 22) as f32, b.rect.centery() as f32);
            c.circle(theme::make(name, "dark").primary_grad.0, p, 7.0);
            if *name == th.name {
                c.ring(th.text, p, 11.0, 2.0, 255);
            }
        }
        let shown = THEME_NAMES.iter().find(|n| n.0 == th.name).map(|n| n.1).unwrap_or("");
        text(c, shown, 32, th.text, (b.rect.right() - 20, b.rect.centery()), "midright", 110, SB);
    }

    /// Settings, top bar: the board software's version, or "Update ready" when there is a newer one.
    fn software_button(&mut self, c: &mut Canvas) {
        let th = theme::t();
        let b = self.add_button(c, Rect::new(W - 316 - 12 - 250, 12, 250, 56), "", Act::OpenSoftware, None, None, 32);
        if system::update_state().get("available").is_some_and(model::truthy) {
            c.circle(th.green, ((b.rect.x + 28) as f32, b.rect.centery() as f32), 8.0);
            text(c, "Update ready", 32, th.text, (b.rect.x + 48, b.rect.centery()), "midleft", b.rect.w - 62, SB);
        } else {
            text(c, "Software", 30, th.dim, (b.rect.x + 20, b.rect.centery()), "midleft", 0, M);
            let v = self.version.clone();
            text(c, &v, 32, th.text, (b.rect.right() - 20, b.rect.centery()), "midright", 110, SB);
        }
    }

    fn draw_settings(&mut self, c: &mut Canvas, user: &str, status: &str) {
        let th = theme::t();
        let st = system::get();
        self.screen_title(c, "Settings", Act::SettingsBack);
        self.look_button(c);
        self.software_button(c);
        let (cw, ch) = ((W - 48) / 2, (H - 84 - 32) / 2);
        let cards: Vec<Rect> = (0..4).map(|i| Rect::new(16 + (i % 2) * (cw + 16), 84 + (i / 2) * (ch + 16), cw, ch)).collect();
        let bw = (cw - 48 - 12) / 2;
        let boards = self.snap.boards.len();

        // Account
        let r = cards[0];
        let x = self.settings_card(c, r, "Autodarts account");
        let y = r.bottom() - 84;
        let signed_in = !user.is_empty() && status != "login";
        if signed_in {
            self.draw_avatar(c, (x + 34, r.y + 96), 34, user);
            text(c, user, 40, th.text, (x + 84, r.y + 96), "midleft", cw - 130, M);
        } else {
            text(c, "Not signed in", 38, th.dim, (x, r.y + 96), "midleft", cw - 48, M);
            if self.link.is_some() {
                self.add_button(c, Rect::new(x, y, cw - 48, 64), "Sign in", Act::ShowLogin, Some(th.select), None, 32);
            }
        }
        if self.link.is_some() && signed_in {
            let sure = self.confirm == "signout";
            self.add_button(c, Rect::new(x, y, if boards > 1 { bw } else { cw - 48 }, 64), if sure { "Tap again" } else { "Sign out" },
                            Act::TapTwice("signout", Box::new(Act::SignOut)), Some(if sure { BUST_BG } else { th.btn }), None, 32);
        }
        if boards > 1 {
            self.add_button(c, Rect::new(x + bw + 12, y, bw, 64), "Change board", Act::OpenBoards, None, None, 32);
        }

        // Wi-Fi
        let r = cards[1];
        let x = self.settings_card(c, r, "Network");
        let active = st.networks.iter().find(|n| n.active);
        let kind = wifi::state().0;
        ui::network_icon(c, (x + 30, r.y + 92), wifi::state(), th.panel);
        let name = match active {
            Some(n) => n.ssid.clone(),
            None if kind == "wired" => "Cable".into(),
            None if !st.busy.is_empty() => "Searching ...".into(),
            None => "Not connected".into(),
        };
        text(c, &name, 38, th.text, (x + 76, r.y + 94), "midleft", cw - 120, M);
        let y = r.bottom() - 84;
        self.add_button(c, Rect::new(x, y, if active.is_some() { bw } else { cw - 48 }, 64), "Wi-Fi networks", Act::OpenWifi, None, None, 32);
        if active.is_some() {
            let sure = self.confirm == "disconnect";
            self.add_button(c, Rect::new(x + bw + 12, y, bw, 64), if sure { "Tap again" } else { "Disconnect" },
                            Act::TapTwice("disconnect", Box::new(Act::Disconnect)), Some(if sure { BUST_BG } else { th.btn }), None, 32);
        }

        // Time
        let r = cards[2];
        let x = self.settings_card(c, r, "Time");
        if let Some(d) = gfx::big_number(&local_now().format("%H:%M:%S").to_string(), 230, 56, th.text, 1.0, D) {
            c.blit(&d, x, r.y + 62);
        }
        let (line, col) = if st.busy == "time" || st.busy == "check" {
            ("Checking ...".to_string(), th.dim)
        } else {
            match st.clock_offset {
                None => ("Not checked".into(), th.dim),
                Some(o) if o.abs() <= 2.0 => ("Correct".into(), th.green),
                Some(o) => (format!("{} {:.0} s", lang::tr("Off by"), o.abs()), th.amber),
            }
        };
        text(c, &line, 30, col, (x + 250, r.y + 90), "midleft", cw - 290, M);
        let y = r.bottom() - 84;
        let busy = st.busy == "time";
        self.add_button(c, Rect::new(x, y, cw - 48, 64), if busy { "Syncing ..." } else { "Sync time now" },
                        if busy { Act::Nothing } else { Act::SyncTime }, None, None, 32);

        // Language and the rest
        let r = cards[3];
        let x = self.settings_card(c, r, "Language & power");
        for (i, (code, label)) in lang::LANGUAGES.iter().enumerate() {
            let on = lang::current() == *code;
            self.add_button(c, Rect::new(x + i as i32 * (bw + 12), r.y + 60, bw, 60), label, Act::SetLanguage(code.to_string()),
                            Some(if on { th.select } else { th.btn }), Some(if on { th.text } else { th.dim }), 32);
        }
        let y = r.bottom() - 84;
        let tw = (cw - 48 - 24) / 3;
        self.add_button(c, Rect::new(x, y, tw, 64), "Energy", Act::OpenEnergy, None, None, 30);
        if on_pi() {
            for (i, (key, label, msg)) in [("reboot", "Restart", "Restarting ..."), ("poweroff", "Shut down", "Shutting down ...")]
                .into_iter().enumerate() {
                let sure = self.confirm == key; // Restart orange, Shut down red; brighter while it waits for the 2nd tap
                let color = if key == "reboot" { if sure { TAKEOUT_EDGE } else { TAKEOUT_BG } } else if sure { th.red } else { BUST_BG };
                self.add_button(c, Rect::new(x + (i as i32 + 1) * (tw + 12), y, tw, 64), if sure { "Tap again" } else { label },
                                Act::TapTwice(key, Box::new(Act::Power(key, msg))), Some(color),
                                Some(if sure && key == "reboot" { (20, 12, 4) } else { th.text }), 30);
            }
        } else {
            self.add_button(c, Rect::new(x + tw + 12, y, cw - 48 - tw - 12, 64), "Quit", Act::Quit, None, None, 30);
        }
    }

    fn energy_row(&mut self, c: &mut Canvas, y: i32, label: &str, key: &str, options: &[(&str, Value)], w: i32, mode: bool) {
        let th = theme::t();
        text(c, label, 34, th.dim, (24, y + 35), "midleft", 206, M);
        for (i, (shown, value)) in options.iter().enumerate() {
            let on = self.setup.get(key) == Some(value);
            let act = if mode { Act::SetMode(value.as_str().unwrap_or("dark").into()) } else { Act::EnergyOption(key.into(), value.clone()) };
            self.add_button(c, Rect::new(240 + i as i32 * (w + 10), y, w, 70), shown, act,
                            Some(if on { th.select } else { th.btn }), Some(if on { th.text } else { th.dim }), 34);
        }
    }

    fn draw_energy(&mut self, c: &mut Canvas) {
        let th = theme::t();
        self.screen_title(c, "Energy", Act::OpenSettings);
        self.energy_row(c, 92, "Light / dark", "colors", &[("Dark", json!("dark")), ("Light", json!("light")), ("By time", json!("auto"))], 236, true);
        self.energy_row(c, 176, "Idle after", "dim_after",
                        &[("1 min", json!(1)), ("5 min", json!(5)), ("15 min", json!(15)), ("30 min", json!(30)), ("Never", json!(0))], 142, false);
        self.energy_row(c, 260, "Idle screen", "idle_screen", &[("Dimmed", json!("dim")), ("Big clock", json!("clock")), ("Black", json!("black"))], 236, false);
        self.energy_row(c, 344, "In a match", "match_bright", &[("Stay bright", json!(true)), ("Go idle too", json!(false))], 361, false);
        text(c, "By time: light from 7:00, dark from 19:00. Idle starts after this long without a tap or a dart;",
             26, th.dim, (24, 452), "midleft", W - 48, M);
        text(c, "a tap or a dart wakes the screen, the first tap only wakes it.", 26, th.dim, (24, 484), "midleft", W - 48, M);
        self.add_button(c, Rect::new(24, H - 82, 420, 66), "Show idle screen now", Act::IdleNow, None, None, 32);
    }

    /// (headline, second line, colour, progress in % or None) for the software screen.
    fn software_status(&self, st: &Value) -> (String, String, Rgb, Option<i64>) {
        let th = theme::t();
        let t = now();
        let latest = sget(st, "latest");
        let phase = sget(st, "phase");
        let (asked_at, what) = *self.sw_asked.lock().unwrap();
        let asked = t - asked_at < 20.0;
        if software_working(st) {
            let target = { let x = sget(st, "target"); if x.is_empty() { latest.clone() } else { x } };
            if phase == "downloading" {
                let p = model::num(st.get("progress")).unwrap_or(0);
                return (format!("{} {}", lang::tr("Downloading version"), target), format!("{p} %"), th.text, Some(p));
            }
            if phase == "installing" {
                return (format!("{} {}", lang::tr("Installing version"), target), "Please wait, this takes a minute.".into(), th.text, Some(100));
            }
            return ("Restarting ...".into(), "The scoreboard comes back by itself.".into(), th.text, Some(100));
        }
        if asked && what == "install" && fget(st, "started") < asked_at {
            return ("Starting the update ...".into(), String::new(), th.dim, None);
        }
        if asked && what == "check" && fget(st, "checked") < asked_at {
            return ("Checking for updates ...".into(), String::new(), th.dim, None);
        }
        let msg = sget(st, "message");
        if wall() - fget(st, "finished") < 600.0 && (phase == "done" || phase == "failed") && !msg.is_empty() {
            return (msg, sget(st, "detail"), if phase == "done" { th.green } else { th.red }, None);
        }
        if st.get("available").is_some_and(model::truthy) {
            let notes = { let n = sget(st, "notes"); if n.is_empty() { "The scoreboard restarts once (about 20 seconds).".into() } else { n } };
            return (format!("{} {} {}", lang::tr("Version"), latest, lang::tr("is ready")), notes, th.green, None);
        }
        if st.get("needs_image").is_some_and(model::truthy) {
            return (format!("{} {} {}", lang::tr("Version"), latest, lang::tr("needs a newer SD card image")),
                    "Flash the newest image from GitHub to get it.".into(), th.amber, None);
        }
        let err = sget(st, "error");
        if !err.is_empty() {
            return ("Could not check for updates".into(), err, th.amber, None);
        }
        let note = sget(st, "note");
        if !note.is_empty() {
            return (note, String::new(), th.dim, None);
        }
        if fget(st, "checked") > 0.0 && !latest.is_empty() {
            return ("Up to date".into(), String::new(), th.green, None);
        }
        ("Not checked yet".into(), String::new(), th.dim, None)
    }

    /// Settings > Software: the board software's version, and updating it.
    fn draw_software(&mut self, c: &mut Canvas) {
        let th = theme::t();
        let st = system::update_state();
        self.screen_title(c, "Board software", Act::SoftwareBack);
        let r = Rect::new(16, 84, W - 32, H - 100);
        card(c, r, 22);
        let x = r.x + 32;
        text(c, "Installed", 28, th.dim, (x, r.y + 24), "topleft", 0, M);
        let v = self.version.clone();
        text(c, &v, 110, th.text, (x - 4, r.y + 54), "topleft", 0, B);
        let image = sget(&st, "image");
        if !image.is_empty() {
            text(c, &format!("{} {}", lang::tr("SD card image"), image), 28, th.dim, (x, r.y + 150), "topleft", 0, M);
        }
        let (head, detail, color, progress) = self.software_status(&st);
        let y = r.y + 214;
        text(c, &head, 44, color, (x, y), "topleft", r.w - 64, SB);
        if !detail.is_empty() {
            let d = if detail.chars().count() <= 90 { detail } else { detail.chars().take(88).collect::<String>() + "..." };
            text(c, &d, 30, th.dim, (x, y + 52), "topleft", r.w - 64, M);
        }
        if let Some(p) = progress {
            let bar = Rect::new(x, y + 100, r.w - 64, 12);
            c.round_rect(th.key_dark, bar, 6, 0);
            if p > 0 {
                c.round_rect(th.select, Rect::new(bar.x, bar.y, 12.max(bar.w * p as i32 / 100), bar.h), 6, 0);
            }
        }
        let by = r.bottom() - 88;
        let checked = fget(&st, "checked");
        if checked > 0.0 {
            if let Some(d) = chrono::DateTime::from_timestamp(checked as i64, 0) {
                let d = d.with_timezone(&chrono::Local);
                let when = d.format(if wall() - checked < 86400.0 { "%H:%M" } else { "%d.%m. %H:%M" }).to_string();
                text(c, &format!("{} {}", lang::tr("Last checked"), when), 26, th.dim, (x, by - 34), "topleft", 0, M);
            }
        }
        let busy = software_working(&st) || now() - self.sw_asked.lock().unwrap().0 < 20.0;
        self.add_button(c, Rect::new(x, by, 300, 64), "Check now", if busy { Act::Nothing } else { Act::SoftwareDo("check") }, None, None, 32);
        if st.get("available").is_some_and(model::truthy) && !busy {
            let sure = self.confirm == "update";
            let label = if sure { "Tap again to update".to_string() } else { format!("{} {}", lang::tr("Update to"), sget(&st, "latest")) };
            self.add_button(c, Rect::new(r.right() - 32 - 420, by, 420, 64), &label,
                            Act::TapTwice("update", Box::new(Act::SoftwareDo("install"))), Some(th.primary), Some(th.primary_on), 32);
        }
    }

    fn draw_wifi(&mut self, c: &mut Canvas) {
        let th = theme::t();
        let st = system::get();
        self.screen_title(c, "Wi-Fi networks", Act::WifiBack);
        let busy = match st.busy.as_str() {
            "scan" => Some("Searching ..."),
            "connect" => Some("Connecting ..."),
            "disconnect" => Some("Disconnecting ..."),
            _ => None,
        };
        self.add_button(c, Rect::new(W - 236, 12, 220, 56), busy.unwrap_or("Refresh"), if busy.is_some() { Act::Nothing } else { Act::Scan },
                        None, None, 32);
        if !st.wifi_error.is_empty() && st.networks.is_empty() {
            text(c, &st.wifi_error, 40, th.dim, (W / 2, H / 2), "center", W - 80, M);
            return;
        }
        if st.networks.is_empty() {
            text(c, if st.busy.is_empty() { "No networks found" } else { "Searching ..." }, 40, th.dim, (W / 2, H / 2), "center", 0, M);
            return;
        }
        for (i, n) in st.networks.iter().take(6).enumerate() {
            let r = Rect::new(16, 84 + i as i32 * 84, W - 32, 72);
            let col = if n.active { mix(th.panel, th.select, 0.2) } else { th.panel };
            let b = Button::new(r, "", Act::PickNetwork(n.ssid.clone())).color(col);
            c.round_rect(if self.is_pressed(&b) { th.btn_down } else { col }, r, 16, 0);
            self.buttons.push(b);
            ui::network_icon(c, (r.x + 40, r.centery() - 2), ("wifi", n.signal), col);
            gfx::text_raw(c, &n.ssid, 36, th.text, (r.x + 84, r.centery()), "midleft", Some(W - 420), M);
            let tag = if n.active { "Connected" } else if n.known { "Saved" } else { "" };
            if !tag.is_empty() {
                text(c, tag, 28, if n.active { th.green } else { th.dim }, (r.right() - 70, r.centery()), "midright", 0, M);
            }
            if n.secure {
                ui::lock_icon(c, (r.right() - 36, r.centery()), th.dim);
            }
        }
    }

    /// Sign-in with the phone: QR code on the left, the steps and the code on the right.
    fn draw_login(&mut self, c: &mut Canvas, link: &str, code: &str, signed_out: bool) {
        let th = theme::t();
        let title = if signed_out { "Signed out by Autodarts - please sign in again" } else { "Sign in to Autodarts" };
        self.back_button(c, Act::HideLogin);
        text(c, title, 40, if signed_out { th.amber } else { th.text }, (W / 2, 40), "center", W - 2 * 190, B);
        let qr_box = Rect::new(16, 72, 420, 512);
        c.round_rect((255, 255, 255), qr_box, 22, 0);
        if let Some(q) = ui::qr(link, 372) {
            c.blit(&q, qr_box.centerx() - 186, qr_box.y + 24);
        }
        text(c, "Scan with your phone", 32, (22, 24, 28), (qr_box.centerx(), qr_box.bottom() - 70), "center", 0, SB);
        text(c, &format!("{}  {}", lang::tr("Code"), code), 26, (90, 96, 110), (qr_box.centerx(), qr_box.bottom() - 34),
             "center", qr_box.w - 40, M);

        let cd = Rect::new(452, 72, W - 452 - 16, 512);
        card(c, cd, 22);
        let (x, fw) = (cd.x + 32, cd.w - 64);
        text(c, "Or sign in here", 34, th.text, (x, cd.y + 28), "topleft", 0, M);
        let busy = self.snap.login_busy;
        let user = self.login_user.clone();
        for (label, value, act, y) in [("Username or email", user.as_str(), Act::OpenAccountLogin, cd.y + 96),
                                       ("Password", "", Act::OpenPasswordLogin, cd.y + 236)] {
            text(c, label, 26, th.dim, (x, y), "topleft", 0, M);
            let f = Button::new(Rect::new(x, y + 34, fw, 80), "", if busy { Act::Nothing } else { act });
            c.round_rect(if self.is_pressed(&f) { th.btn_down } else { th.bg }, f.rect, 16, 0);
            c.round_rect(th.outline, f.rect, 16, 2);
            let shown = if !value.is_empty() { value } else if label != "Password" { "Tap to type" } else { "••••••••" };
            let col = if value.is_empty() { th.faint } else { th.text };
            if value.is_empty() {
                text(c, shown, 36, col, (f.rect.x + 22, f.rect.centery() + 1), "midleft", fw - 44, M);
            } else {
                gfx::text_raw(c, shown, 36, col, (f.rect.x + 22, f.rect.centery() + 1), "midleft", Some(fw - 44), M);
            }
            self.buttons.push(f);
        }
        if busy {
            text(c, "Signing in ...", 36, th.amber, (cd.centerx(), cd.bottom() - 60), "center", 0, M);
        } else {
            text(c, "The password is not stored", 24, th.faint, (cd.centerx(), cd.bottom() - 52), "center", 0, M);
        }
    }

    // --- the match ----------------------------------------------------------------------------------------
    fn row_heights(n: usize, active: Option<usize>) -> Vec<i32> {
        let avail = H - 2 * EDGE;
        if n <= 1 {
            return vec![avail];
        }
        let big_h = if n == 2 { 300 } else if n <= 4 { 324 } else { 294 };
        let Some(a) = active else { return vec![(avail - ROW_GAP * (n as i32 - 1)) / n as i32; n] };
        let small_h = (avail - big_h - ROW_GAP * (n as i32 - 1)) / (n as i32 - 1);
        (0..n).map(|i| if i == a { big_h } else { small_h }).collect()
    }

    fn draw_match(&mut self, c: &mut Canvas, v: &MatchView, status: &str, t: f64) {
        let th = theme::t();
        if self.fix.is_some() && v.winner.is_none() {
            self.draw_fix(c); // the correction fills the screen
            return;
        }
        let active = v.players.iter().position(|p| p.active);
        let mut y = EDGE;
        for (p, h) in v.players.iter().zip(Self::row_heights(v.players.len(), active)) {
            let r = Rect::new(EDGE, y, W - 2 * EDGE, h);
            if p.active {
                self.draw_active_row(c, r, p, v);
            } else {
                draw_row(c, r, p);
            }
            y += h + ROW_GAP;
        }
        if status != "online" {
            c.circle(if status == "offline" { th.red } else { th.amber }, ((W - 14) as f32, 14.0), 8.0);
        }
        if t < self.controls_until {
            self.draw_controls(c);
        }
        if let Some(w) = &v.winner {
            draw_winner(c, w);
        }
    }

    fn draw_active_row(&mut self, c: &mut Canvas, r: Rect, p: &PlayerView, v: &MatchView) {
        let th = theme::t();
        let takeout = self.takeout && !v.busted && v.winner.is_none();
        c.round_rect(if v.busted { BUST_BG } else if takeout { TAKEOUT_BG } else { th.panel_active }, r, 18, 0);
        c.round_rect(if v.busted { th.red } else if takeout { TAKEOUT_EDGE } else { th.edge_active }, r, 18, 3);
        if let Some(img) = gfx::big_number(&p.score, W - 470, r.h - 14, th.active_digits, 1.12, D) {
            let ir = Rect::anchored(img.width() as i32, img.height() as i32, (r.right() - 14, r.centery()), "midright");
            c.blit(&img, ir.x, ir.y);
        }
        let x = r.x + 22;
        let size = if r.h >= 280 { 80 } else { 64 };
        let nr = text(c, &p.name, size, ON_DARK, (x, r.y + 10), "topleft", 440, B);
        let info = format!("Legs {}{}", p.legs, if p.sets > 0 { format!(" · Sets {}", p.sets) } else { String::new() });
        let ir = text(c, &info, 32, if takeout { (255, 214, 170) } else { th.active_sub }, (x + 2, nr.bottom() + 6), "topleft", 430, M);

        // a coloured label: BUST, bull-off or the checkout
        let label: Option<(String, Rgb, Rgb, i32)> = if v.busted {
            Some(("BUST".into(), ON_DARK, th.red, 60))
        } else if takeout {
            Some(("Remove darts".into(), (60, 28, 0), TAKEOUT_EDGE, 54))
        } else if v.bull_off {
            Some(("Bull-off".into(), CHECKOUT, (58, 46, 8), 50))
        } else {
            v.checkout.as_ref().map(|co| (co.clone(), CHECKOUT, (58, 46, 8), 50))
        };
        if let Some((label, fg, bg, size)) = label {
            let lw = 440.min(ui::font_w(&lang::tr(&label), size) + 36);
            let pill = Rect::new(x, ir.bottom() + 12, lw, ui::font_h(size) + 8);
            c.round_rect(bg, pill, 14, 0);
            text(c, &label, size, fg, (pill.x + 18, pill.centery() + 2), "midleft", lw - 30, B);
        }

        // this visit's darts along the bottom of the card
        let (bw, bh, g) = (120, 72, 10);
        let by = r.bottom() - bh - 14;
        for i in 0..3usize {
            let bx = Rect::new(x + i as i32 * (bw + g), by, bw, bh);
            c.round_rect(if v.busted { BUST_BOX } else if takeout { (100, 46, 0) } else { th.dart_box }, bx, 16, 0);
            if self.fix.as_ref().is_some_and(|f| f.index == i) {
                c.round_rect(th.edge_active, bx, 16, 3);
            }
            if v.winner.is_none() && i <= v.darts.len() {
                // a dart, or the next one: tap to correct it
                self.buttons.push(Button::new(bx.inflate(8, 16), "", Act::OpenFix(i, v.darts.clone())));
            }
            let has = i < v.darts.len();
            let label = if has { v.darts[i].clone() } else { "-".into() };
            let color = if has { if label == "Miss" { BRIGHT_RED } else { ON_DARK } } else { th.active_sub };
            text(c, &label, 46, color, bx.center(), "center", bw - 10, SB);
        }
    }

    /// The match buttons along the bottom; shown for a few seconds after a tap on the scoreboard.
    fn draw_controls(&mut self, c: &mut Canvas) {
        let th = theme::t();
        let h = 84;
        c.rect_a((8, 10, 14), Rect::new(0, H - h - 16, W, h + 16), 235);
        let g = 12;
        let bw = (W - 24 - 4 * g) / 5;
        let sure = self.confirm == "endmatch";
        let items: [(&str, Act, Rgb); 5] = [
            ("Undo", Act::Undo, th.btn),
            ("Next player", Act::NextPlayer, th.btn),
            ("Reset board", Act::ResetBoard, (196, 116, 18)),
            ("Calibrate", Act::Calibrate, (104, 62, 186)),
            (if sure { "Tap again" } else { "End match" }, Act::TapTwice("endmatch", Box::new(Act::EndNow)),
             if sure { th.red } else { (170, 40, 60) }),
        ];
        for (i, (label, act, color)) in items.into_iter().enumerate() {
            let b = Button::new(Rect::new(12 + i as i32 * (bw + g), H - h - 8, bw, h), label, Act::KeepControls(Box::new(act)))
                .color(color).size(34);
            self.push(c, b);
        }
    }

    /// The numbers on a drum: the one in the middle big and bright, the others fading away.
    fn draw_wheel(&self, c: &mut Canvas, pos: f64) {
        let th = theme::t();
        card(c, WHEEL, 24);
        let (cy, cx) = (WHEEL.centery(), WHEEL.centerx());
        let band = Rect::new(WHEEL.x + 10, cy - WHEEL_ROW / 2, WHEEL.w - 20, WHEEL_ROW);
        c.round_rect(mix(th.panel, th.select, 0.22), band, 18, 0);
        c.round_rect(mix(th.panel, th.select, 0.6), band, 18, 2);
        let inner = WHEEL.inflate(-4, -4);
        let base = pos.floor() as i64;
        for area in [Rect::new(inner.x, inner.y, inner.w, band.y - inner.y),
                     Rect::new(inner.x, band.bottom(), inner.w, inner.bottom() - band.bottom())] {
            c.set_clip(area, 0.0);
            for k in base - 4..base + 6 {
                let d = (k as f64 - pos).abs();
                if d < 3.0 {
                    let col = mix(th.dim, th.panel, (d / 3.0).powf(1.8).min(1.0));
                    let y = (cy as f64 + (k as f64 - pos) * WHEEL_ROW as f64).round_ties_even() as i32 + 2;
                    gfx::text_raw(c, &ORDER[k.rem_euclid(20) as usize].to_string(), 64, col, (cx, y), "center", None, SB);
                }
            }
        }
        c.set_clip(band, 0.0);
        for k in [base, base + 1] {
            let y = (cy as f64 + (k as f64 - pos) * WHEEL_ROW as f64).round_ties_even() as i32 + 3;
            gfx::text_raw(c, &ORDER[k.rem_euclid(20) as usize].to_string(), 92, th.text, (cx, y), "center", None, B);
        }
        c.clear_clip();
    }

    /// Correction: turn the wheel to the number, tap the field. 25, Bull and Miss as buttons.
    fn draw_fix(&mut self, c: &mut Canvas) {
        let th = theme::t();
        ui::paint_background(c);
        let (index, was, pos) = {
            let f = self.fix.as_ref().unwrap();
            (f.index, ui::field_name(&f.was), f.pos)
        };
        let num = self.wheel_number();
        self.draw_wheel(c, pos);
        let mut wheel = Button::new(WHEEL, "", Act::Nothing);
        wheel.wheel = true; // the event loop turns it with the finger
        self.buttons.push(wheel);

        let x0 = WHEEL.right() + 16;
        let rw = W - 16 - x0;
        text(c, &format!("{} {}", lang::tr("Dart"), index + 1), 60, th.text, (x0 + 6, 46), "midleft", 0, B);
        let read = if was.is_empty() { lang::tr("No dart yet") } else { format!("{} {}", lang::tr("Camera read"), was) };
        text(c, &read, 32, th.dim, (x0 + 8, 88), "midleft", rw - 220, M);
        let cancel = Button::new(Rect::new(W - 16 - 190, 20, 190, 76), "Cancel", Act::CloseFix).size(40);
        self.push(c, cancel);

        let mut field = |me: &mut App, c: &mut Canvas, r: Rect, label: String, title: String, points: String, color: Option<Rgb>,
                         fg: Option<Rgb>| {
            let mut b = Button::new(r, "", Act::FixPick(label.clone()));
            if let Some(col) = color {
                b = b.color(col);
            }
            me.push(c, b);
            if label == was {
                c.round_rect(th.amber, r, 14, 3); // what the camera read: ringed in yellow
            }
            let fg = fg.unwrap_or(th.text);
            if !points.is_empty() {
                gfx::text_raw(c, &title, 52, fg, (r.x + 28, r.centery() + 1), "midleft", Some(r.w - 150), SB);
                gfx::text_raw(c, &points, 40, if label == was { th.amber } else { th.dim }, (r.right() - 26, r.centery() + 1),
                              "midright", None, SB);
            } else {
                gfx::text_raw(c, &title, 52, fg, r.center(), "center", Some(r.w - 24), SB);
            }
        };
        for (k, name) in ["Single", "Double", "Triple"].iter().enumerate() {
            field(self, c, Rect::new(x0, 112 + k as i32 * 116, rw, 104), format!("{}{}", ["S", "D", "T"][k], num),
                  format!("{} {}", lang::tr(name), num), (num * (k as i32 + 1)).to_string(), None, None);
        }
        let bw = (rw - 24) / 3;
        for (k, (label, color, fg)) in [("25", None, None), ("Bull", None, None), ("Miss", Some(BUST_BOX), Some(BRIGHT_RED))]
            .into_iter().enumerate() {
            let w = if k < 2 { bw } else { rw - 2 * (bw + 12) };
            field(self, c, Rect::new(x0 + k as i32 * (bw + 12), 460, w, 124), label.into(), lang::tr(label), String::new(), color, fg);
        }
    }
}

fn gear_icon_on(c: &mut Canvas, b: &Button, color: Rgb, hole: Rgb) {
    ui::gear_icon(c, b.rect.center(), 26, color, hole);
}

fn software_working(st: &Value) -> bool {
    matches!(sget(st, "phase").as_str(), "downloading" | "installing" | "restarting") && wall() - fget(st, "started") < 1800.0
}

fn rotate_bgr(bgr: &mut [u8]) {
    let n = bgr.len() / 3;
    for i in 0..n / 2 {
        let j = n - 1 - i;
        for k in 0..3 {
            bgr.swap(i * 3 + k, j * 3 + k);
        }
    }
}

fn draw_row(c: &mut Canvas, r: Rect, p: &PlayerView) {
    let th = theme::t();
    card(c, r, 16);
    c.set_clip(r, 0.0); // nothing of this card may spill into the next one
    let info = format!("Legs {}{}", p.legs, if p.sets > 0 { format!(" · Sets {}", p.sets) } else { String::new() });
    let name_w = W - 560 - 40;
    let (info_size, gap) = (30, 2);
    let info_h = ui::font_h(info_size);
    let name_size = 96.min(((r.h - info_h - gap - 10) as f64 / 0.75) as i32);
    if name_size >= 44 {
        let block = ui::font_h(name_size) + gap + info_h;
        let top = r.centery() - block / 2;
        let x = r.x + 24;
        let nr = text(c, &p.name, name_size, th.dim, (x, top), "topleft", name_w - (x - r.x), SB);
        text(c, &info, info_size, th.faint, (x + 2, nr.bottom() + gap), "topleft", name_w - (x - r.x), M);
    } else {
        let x = r.x + 20;
        let nr = text(c, &p.name, (r.h as f64 * 0.95) as i32, th.dim, (x, r.centery() + 2), "midleft",
                      name_w - (x - r.x), SB);
        let room = name_w - (nr.right() - r.x) - 24;
        if room > 120 {
            text(c, &info, 20.max((r.h as f64 * 0.4) as i32), th.faint, (nr.right() + 24, r.centery() + 2), "midleft", room, M);
        }
    }
    if let Some(img) = gfx::big_number(&p.score, W - 560, r.h - 12, th.score_dim, 1.12, D) {
        let ir = Rect::anchored(img.width() as i32, img.height() as i32, (r.right() - 14, r.centery()), "midright");
        c.blit(&img, ir.x, ir.y);
    }
    c.clear_clip();
}

fn draw_winner(c: &mut Canvas, name: &str) {
    let th = theme::t();
    let r = Rect::new(80, 120, W - 160, 260);
    ui::shade(c, 150);
    c.round_rect(th.panel_active, r, 24, 0);
    c.round_rect(th.edge_active, r, 24, 4);
    text(c, "Game shot and the match", 40, BRIGHT_GREEN, (r.centerx(), r.y + 60), "center", 0, SB);
    text(c, name, 110, ON_DARK, (r.centerx(), r.centery() + 30), "center", r.w - 40, B);
}
